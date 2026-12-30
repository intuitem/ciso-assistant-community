import type {
	AuditCardWidget,
	BreakdownWidget,
	ChatWidgetPayload,
	ContextRef,
	FrameworkCoverageWidget,
	ObjectTableWidget,
	RiskMatrixWidget,
	TimelineGroup,
	TimelineWidget,
	WidgetHeaderFields,
	WidgetLink,
	WidgetQuery
} from '../types';

const isAppPath = (value: unknown): value is string =>
	typeof value === 'string' && value.startsWith('/') && !value.startsWith('//');

const isRecord = (value: unknown): value is Record<string, any> =>
	!!value && typeof value === 'object' && !Array.isArray(value);

const isIsoDate = (value: unknown): value is string =>
	typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value);

const count = (value: unknown): number => Math.max(0, Math.floor(Number(value) || 0));

type Raw = Record<string, any>;

function parseQuery(value: unknown): WidgetQuery {
	return isRecord(value) && typeof value.model === 'string' ? value : {};
}

function parseHeader(data: Raw): WidgetHeaderFields {
	return {
		title: String(data.title ?? ''),
		// in-app paths only: a link never leaves the application
		list_url: isAppPath(data.list_url) ? data.list_url : '',
		filters: Array.isArray(data.filters) ? data.filters.map(String) : [],
		total_count: Number(data.total_count) || 0,
		query: parseQuery(data.query)
	};
}

function parseLink(item: any): WidgetLink {
	return {
		id: String(item?.id ?? ''),
		name: String(item?.name ?? ''),
		url: isAppPath(item?.url) ? item.url : ''
	};
}

function parseObjectTable(data: Raw): ObjectTableWidget | null {
	if (!Array.isArray(data.columns) || !Array.isArray(data.rows)) return null;
	const columns: string[] = data.columns.map(String);
	const rows = data.rows
		.filter((row: any) => row && typeof row === 'object')
		.map((row: any) => ({
			id: String(row.id ?? ''),
			name: String(row.name ?? ''),
			ref_id: String(row.ref_id ?? ''),
			url: isAppPath(row.url) ? row.url : '',
			cells: columns.map((_, i) => String(row.cells?.[i] ?? ''))
		}));
	if (rows.length === 0) return null;
	const header = parseHeader(data);
	return {
		kind: 'object_table',
		...header,
		total_count: header.total_count || rows.length,
		columns,
		rows,
		page: Number(data.page) || 1,
		total_pages: Number(data.total_pages) || 1
	};
}

function parseBreakdown(data: Raw): BreakdownWidget | null {
	if (!Array.isArray(data.series)) return null;
	const series = data.series
		.filter((entry: any) => entry && Array.isArray(entry.items))
		.map((entry: any) => ({
			field: String(entry.field ?? ''),
			items: entry.items
				.filter((item: any) => item && Number(item.count) > 0)
				.map((item: any) => ({
					label: String(item.label ?? ''),
					count: Number(item.count),
					...(isRecord(item.filter) && { filter: item.filter })
				}))
		}))
		.filter((entry: BreakdownWidget['series'][number]) => entry.items.length > 0);
	if (series.length === 0) return null;
	return { kind: 'breakdown', ...parseHeader(data), series };
}

function parseRiskMatrix(data: Raw): RiskMatrixWidget | null {
	const grid: number[][] = Array.isArray(data.grid)
		? data.grid.filter(Array.isArray).map((row: any[]) => row.map((level) => count(level)))
		: [];
	const width = grid[0]?.length ?? 0;
	// a rectangular grid, or nothing: cells are addressed by index
	if (!width || grid.some((row) => row.length !== width)) return null;
	if (!Array.isArray(data.levels) || !Array.isArray(data.scopes)) return null;

	const names = (value: unknown, size: number): string[] =>
		Array.from({ length: size }, (_, i) => String((value as any)?.[i] ?? i + 1));

	const scopes = data.scopes
		.filter((scope: any) => scope && Array.isArray(scope.cells))
		.map((scope: any) => ({
			scope: String(scope.scope ?? ''),
			rated: count(scope.rated),
			unrated: count(scope.unrated),
			cells: scope.cells
				.filter(
					(cell: any) =>
						cell &&
						Number.isInteger(cell.probability) &&
						Number.isInteger(cell.impact) &&
						cell.probability >= 0 &&
						cell.probability < grid.length &&
						cell.impact >= 0 &&
						cell.impact < width &&
						count(cell.count) > 0
				)
				.map((cell: any) => ({
					probability: cell.probability,
					impact: cell.impact,
					count: count(cell.count),
					items: (Array.isArray(cell.items) ? cell.items : []).map((item: any) => ({
						...parseLink(item),
						ref_id: String(item?.ref_id ?? '')
					}))
				}))
		}))
		.filter((scope: RiskMatrixWidget['scopes'][number]) => scope.cells.length > 0);
	if (scopes.length === 0) return null;

	return {
		kind: 'risk_matrix',
		...parseHeader(data),
		name: String(data.name ?? ''),
		probability: names(data.probability, grid.length),
		impact: names(data.impact, width),
		levels: data.levels.map((level: any) => ({
			name: String(level?.name ?? ''),
			// a colour, never markup: it goes into a style attribute
			hexcolor: /^#[0-9a-fA-F]{6}$/.test(level?.hexcolor) ? level.hexcolor : ''
		})),
		grid,
		scenario_count: count(data.scenario_count),
		scopes
	};
}

function parseAuditCard(data: Raw): AuditCardWidget | null {
	if (!Array.isArray(data.audits)) return null;
	const audits = data.audits
		.filter((audit: any) => audit && Array.isArray(audit.results))
		.map((audit: any) => ({
			...parseLink(audit),
			framework: String(audit.framework ?? ''),
			progress: Math.min(100, count(audit.progress)),
			results: audit.results.map((entry: any) => ({
				result: String(entry?.result ?? ''),
				count: count(entry?.count)
			})),
			score: typeof audit.score === 'number' ? audit.score : null,
			max_score: typeof audit.max_score === 'number' ? audit.max_score : null
		}));
	if (audits.length === 0) return null;
	return { kind: 'audit_card', ...parseHeader(data), audits };
}

function parseTimelineGroup(value: any): TimelineGroup {
	const items = (Array.isArray(value?.items) ? value.items : [])
		.filter((item: any) => isIsoDate(item?.date))
		.map((item: any) => ({ ...parseLink(item), date: item.date as string }));
	return { count: Math.max(count(value?.count), items.length), items };
}

function parseTimeline(data: Raw): TimelineWidget | null {
	if (!isIsoDate(data.today) || !isIsoDate(data.end) || data.end < data.today) return null;
	const overdue = parseTimelineGroup(data.overdue);
	const upcoming = parseTimelineGroup(data.upcoming);
	if (!overdue.count && !upcoming.count) return null;
	return {
		kind: 'timeline',
		...parseHeader(data),
		date_field: String(data.date_field ?? ''),
		today: data.today,
		end: data.end,
		overdue_drill: data.overdue_drill === true,
		overdue,
		upcoming
	};
}

function parseFrameworkCoverage(data: Raw): FrameworkCoverageWidget | null {
	if (!Array.isArray(data.frameworks) || data.frameworks.length !== 2) return null;
	const frameworks = data.frameworks.map((framework: any) => {
		const total = count(framework?.total);
		return {
			name: String(framework?.name ?? ''),
			ref_id: String(framework?.ref_id ?? ''),
			total,
			mapped: Math.min(count(framework?.mapped), total)
		};
	});
	if (frameworks.some((framework: { total: number }) => framework.total === 0)) return null;
	return { kind: 'framework_coverage', frameworks };
}

/**
 * Validate an untyped payload (SSE event or stored context ref).
 * Returns null for unknown kinds and malformed payloads, so an older or newer
 * backend never breaks the message list.
 */
export function parseWidget(raw: unknown): ChatWidgetPayload | null {
	if (!raw || typeof raw !== 'object') return null;
	const data = raw as Raw;
	switch (data.kind) {
		case 'object_table':
			return parseObjectTable(data);
		case 'breakdown':
			return parseBreakdown(data);
		case 'stat': {
			const header = parseHeader(data);
			return header.total_count > 0 ? { kind: 'stat', ...header } : null;
		}
		case 'risk_matrix':
			return parseRiskMatrix(data);
		case 'audit_card':
			return parseAuditCard(data);
		case 'timeline':
			return parseTimeline(data);
		case 'framework_coverage':
			return parseFrameworkCoverage(data);
		case 'empty':
			return { kind: 'empty', ...parseHeader(data) };
		default:
			return null;
	}
}

/** Widgets of a stored message, rebuilt from its context refs on session reload. */
export function widgetsFromRefs(refs: ContextRef[] | undefined | null): ChatWidgetPayload[] {
	if (!Array.isArray(refs)) return [];
	return refs
		.filter((ref) => ref?.source === 'widget')
		.map(parseWidget)
		.filter((widget): widget is ChatWidgetPayload => widget !== null);
}

/**
 * The query a stored user message ran, when it was sent by a click on a widget:
 * a reopened session retries the query, not its label as a question.
 */
export function widgetQueryFromRefs(refs: unknown): WidgetQuery | undefined {
	if (!Array.isArray(refs)) return undefined;
	const ref = refs.find((entry) => entry?.source === 'widget_query');
	const query = parseQuery(ref?.query);
	return typeof query.model === 'string' ? query : undefined;
}

/**
 * True when the widgets are the whole answer. The stored content is then a
 * transcript of them kept for the model's history, not text to display.
 */
export function isPlatformAnswer(refs: ContextRef[] | undefined | null): boolean {
	return Array.isArray(refs) && refs.some((ref) => ref?.source === 'platform_answer');
}
