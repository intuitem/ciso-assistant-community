import { m } from '#paraglide/messages.js';
import { safeTranslate } from '#lib/utils/i18n.js';
import type { ReadableParams } from '#lib/utils/tableFilterSearch.js';

/** Bucket key the backend uses for an unset choice. */
export const UNSET_KEY = '_unset';
/** Query value that selects an unset choice on nullable filters. */
export const UNSET_FILTER_VALUE = '--';

export interface AnalyticsBucket {
	key?: string;
	count: number;
	total: number;
	total_display: string;
}

/** Payload of the applied controls analytics endpoints. */
export interface AnalyticsData {
	count: number;
	count_with_cost: number;
	total_annual_cost: number;
	total_annual_cost_display: string;
	currency: string;
	by_status: (AnalyticsBucket & { status: string })[];
	by_priority: (AnalyticsBucket & { priority: string })[];
	by_category: (AnalyticsBucket & { category: string })[];
	by_csf_function: (AnalyticsBucket & { csf_function: string })[];
	eta_buckets: {
		key: string;
		count: number;
		total: number;
		total_display: string;
		filter?: Record<string, string>;
	}[];
	top_owners: {
		key: string;
		label: string;
		count: number;
		total: number;
		total_display: string;
		status_breakdown: { key: string; status: string; count: number }[];
		priority_breakdown?: { key: string; priority: string; count: number }[];
	}[];
	top_folders: {
		key: string;
		label: string;
		count: number;
		total: number;
		total_display: string;
	}[];
}

export const ETA_PARAMS = ['eta__lt', 'eta__lte', 'eta__gt', 'eta__gte', 'eta__isnull'];

export const ETA_LABELS: Record<string, () => string> = {
	overdue: () => m.overdue(),
	due_30d: () => m.dueIn30Days(),
	due_90d: () => m.dueIn90Days(),
	later: () => m.laterDue(),
	no_eta: () => m.noEtaSet()
};

/** First candidate that has a translation, else the last non-empty candidate. */
export function translateFirst(...candidates: (string | undefined | null)[]): string {
	const present = candidates.filter((c): c is string => !!c);
	for (const candidate of present) {
		const translated = safeTranslate(candidate);
		if (translated && translated !== candidate) return translated;
	}
	return present.at(-1) ?? '';
}

/** Readable form of the eta range carried by `params`, or null when there is none. */
export function etaRangeLabel(params: ReadableParams): string | null {
	if (params.get('eta__isnull') === 'true') return m.noEtaSet();
	const parts = [
		['eta__gte', m.onOrAfter],
		['eta__gt', m.dateAfter],
		['eta__lte', m.onOrBefore],
		['eta__lt', m.dateBefore]
	] as const;
	const label = parts
		.filter(([param]) => params.get(param))
		.map(([param, prefix]) => `${prefix()} ${params.get(param)}`)
		.join(', ');
	if (label) return label;
	return params.get('eta__isnull') === 'false' ? m.etaSet() : null;
}
