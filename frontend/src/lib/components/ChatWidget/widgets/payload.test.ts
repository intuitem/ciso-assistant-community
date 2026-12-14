import { describe, expect, it } from 'vitest';
import { drillQuery, pageQuery } from './drill';
import { isPlatformAnswer, parseWidget, widgetQueryFromRefs, widgetsFromRefs } from './payload';

const header = { title: 'Incidents', list_url: '/incidents', filters: [], total_count: 52 };

const table = {
	kind: 'object_table',
	...header,
	columns: ['status', 'folder'],
	rows: [{ id: 'abc', name: 'lost laptop', ref_id: '', url: '/incidents/abc', cells: ['New'] }],
	page: 1,
	total_pages: 3
};

const breakdown = {
	kind: 'breakdown',
	...header,
	series: [
		{
			field: 'status',
			items: [
				{ label: 'New', count: 40 },
				{ label: 'Closed', count: 12 }
			]
		},
		{ field: 'folder', items: [{ label: 'Global', count: 52 }] }
	]
};

describe('parseWidget', () => {
	it('keeps a well-formed table and pads short rows to the columns', () => {
		const widget = parseWidget({ type: 'widget', ...table });
		expect(widget?.kind).toBe('object_table');
		if (widget?.kind !== 'object_table') return;
		expect(widget.rows[0].cells).toEqual(['New', '']);
		expect(widget.total_count).toBe(52);
		expect(widget.total_pages).toBe(3);
	});

	it('keeps a breakdown with its series in order', () => {
		const widget = parseWidget(breakdown);
		expect(widget?.kind).toBe('breakdown');
		if (widget?.kind !== 'breakdown') return;
		expect(widget.series.map((entry) => entry.field)).toEqual(['status', 'folder']);
		expect(widget.series[0].items).toEqual(breakdown.series[0].items);
	});

	it('drops empty series and a breakdown left with none', () => {
		const sparse = {
			...breakdown,
			series: [
				{ field: 'status', items: [{ label: 'New', count: 0 }] },
				{ field: 'folder', items: [{ label: 'Global', count: 52 }] }
			]
		};
		const widget = parseWidget(sparse);
		expect(widget?.kind === 'breakdown' && widget.series.map((entry) => entry.field)).toEqual([
			'folder'
		]);
		expect(parseWidget({ ...breakdown, series: [] })).toBeNull();
		expect(parseWidget({ ...breakdown, series: 'status' })).toBeNull();
	});

	it('keeps a stat with a number to show', () => {
		expect(parseWidget({ kind: 'stat', ...header })).toEqual({
			kind: 'stat',
			...header,
			query: {}
		});
		expect(parseWidget({ kind: 'stat', ...header, total_count: 0 })).toBeNull();
	});

	it('drops unknown kinds, so a newer backend does not break the list', () => {
		expect(parseWidget({ kind: 'sparkline', items: [] })).toBeNull();
	});

	it('keeps the query of a widget and the filter of a bar', () => {
		const query = { model: 'incident', domain: 'IT' };
		const widget = parseWidget({
			...breakdown,
			query,
			series: [
				{
					field: 'status',
					items: [
						{ label: 'New', count: 40, filter: { status: ['new'] } },
						{ label: '--', count: 12, filter: 'status' }
					]
				}
			]
		});
		if (widget?.kind !== 'breakdown') throw new Error('expected a breakdown');
		expect(widget.query).toEqual(query);
		expect(widget.series[0].items).toEqual([
			{ label: 'New', count: 40, filter: { status: ['new'] } },
			{ label: '--', count: 12 }
		]);
		// a query without a model cannot be run again
		expect(parseWidget({ ...breakdown, query: { status: ['new'] } })?.kind).toBe('breakdown');
		expect((parseWidget({ ...breakdown, query: { status: ['new'] } }) as any).query).toEqual({});
	});

	it('keeps a risk matrix whose cells fit its grid', () => {
		const matrix = {
			kind: 'risk_matrix',
			...header,
			name: '2x2',
			probability: ['Unlikely', 'Likely'],
			impact: ['Minor', 'Critical'],
			levels: [
				{ name: 'Low', hexcolor: '#00ff00' },
				{ name: 'High', hexcolor: 'red; background: url(x)' }
			],
			grid: [
				[0, 0],
				[0, 1]
			],
			scenario_count: 3,
			scopes: [
				{
					scope: 'current',
					rated: 2,
					unrated: 1,
					cells: [
						{
							probability: 1,
							impact: 1,
							count: 2,
							items: [{ id: 's1', name: 'Phishing', ref_id: 'R.1', url: '/risk-scenarios/s1' }]
						},
						// outside the grid: dropped
						{ probability: 5, impact: 0, count: 1, items: [] }
					]
				},
				{ scope: 'residual', rated: 0, unrated: 3, cells: [] }
			]
		};
		const widget = parseWidget(matrix);
		if (widget?.kind !== 'risk_matrix') throw new Error('expected a risk matrix');
		expect(widget.scopes.map((scope) => scope.scope)).toEqual(['current']);
		expect(widget.scopes[0].cells).toHaveLength(1);
		expect(widget.scopes[0].cells[0].items[0].url).toBe('/risk-scenarios/s1');
		// a colour goes into a style attribute: anything else is dropped
		expect(widget.levels.map((level) => level.hexcolor)).toEqual(['#00ff00', '']);
		expect(parseWidget({ ...matrix, grid: [[0, 0], [0]] })).toBeNull();
		expect(parseWidget({ ...matrix, scopes: [] })).toBeNull();
	});

	it('keeps an audit card and bounds its progress', () => {
		const widget = parseWidget({
			kind: 'audit_card',
			...header,
			audits: [
				{
					id: 'a1',
					name: 'ISO audit',
					url: 'https://evil.example/a1',
					framework: 'ISO 27001',
					progress: 140,
					results: [{ result: 'compliant', count: 4 }],
					score: null,
					max_score: 100
				}
			]
		});
		if (widget?.kind !== 'audit_card') throw new Error('expected an audit card');
		expect(widget.audits[0].progress).toBe(100);
		expect(widget.audits[0].url).toBe('');
		expect(widget.audits[0].score).toBeNull();
		expect(parseWidget({ kind: 'audit_card', ...header, audits: [] })).toBeNull();
	});

	it('keeps a timeline with ISO dates only', () => {
		const item = { id: 'c1', name: 'Patch', url: '/applied-controls/c1', date: '2026-12-01' };
		const timeline = {
			kind: 'timeline',
			...header,
			date_field: 'eta',
			today: '2026-12-03',
			end: '2026-12-31',
			overdue: { count: 9, items: [item, { ...item, id: 'c2', date: 'yesterday' }] },
			upcoming: { count: 0, items: [] }
		};
		const widget = parseWidget(timeline);
		if (widget?.kind !== 'timeline') throw new Error('expected a timeline');
		expect(widget.overdue.count).toBe(9);
		expect(widget.overdue.items.map((entry) => entry.id)).toEqual(['c1']);
		// the late figure is a link only when the backend says a filter lists them
		expect(widget.overdue_drill).toBe(false);
		const drillable = parseWidget({ ...timeline, overdue_drill: true });
		expect(drillable?.kind === 'timeline' && drillable.overdue_drill).toBe(true);
		expect(parseWidget({ ...timeline, end: '2026-11-30' })).toBeNull();
		expect(parseWidget({ ...timeline, today: '12/03/2026' })).toBeNull();
		expect(parseWidget({ ...timeline, overdue: { count: 0, items: [] } })).toBeNull();
	});

	it('keeps a framework coverage of exactly two frameworks', () => {
		const frameworks = [
			{ name: 'A', ref_id: 'a', total: 10, mapped: 14 },
			{ name: 'B', ref_id: 'b', total: 20, mapped: 5 }
		];
		const widget = parseWidget({ kind: 'framework_coverage', frameworks });
		if (widget?.kind !== 'framework_coverage') throw new Error('expected a coverage');
		// never more mapped than there are
		expect(widget.frameworks.map((framework) => framework.mapped)).toEqual([10, 5]);
		expect(parseWidget({ kind: 'framework_coverage', frameworks: [frameworks[0]] })).toBeNull();
		expect(
			parseWidget({ kind: 'framework_coverage', frameworks: [frameworks[0], { total: 0 }] })
		).toBeNull();
	});

	it('keeps the notice of a query that matches nothing', () => {
		expect(parseWidget({ kind: 'empty', ...header, total_count: 0 })?.kind).toBe('empty');
	});

	it('drops malformed payloads', () => {
		expect(parseWidget(null)).toBeNull();
		expect(parseWidget({ kind: 'object_table', columns: 'status', rows: [] })).toBeNull();
		expect(parseWidget({ ...table, rows: [] })).toBeNull();
	});

	it('only links to in-app paths', () => {
		const urls = ['https://evil.example/x', '//evil.example/x', 'javascript:alert(1)'];
		for (const url of urls) {
			const widget = parseWidget({ ...table, list_url: url, rows: [{ ...table.rows[0], url }] });
			expect(widget?.kind === 'object_table' && widget.list_url).toBe('');
			expect(widget?.kind === 'object_table' && widget.rows[0].url).toBe('');
			const stat = parseWidget({ kind: 'stat', ...header, list_url: url });
			expect(stat?.kind === 'stat' && stat.list_url).toBe('');
		}
	});
});

describe('widgetsFromRefs', () => {
	it('rebuilds the widgets of a stored message, in order', () => {
		const refs: any[] = [
			{ source: 'orm_query', type: 'Incident', id: 'abc', name: 'lost laptop' },
			{ source: 'widget', ...breakdown },
			{ source: 'query_meta', page: 1 },
			{ source: 'widget', ...table }
		];
		expect(widgetsFromRefs(refs).map((widget) => widget.kind)).toEqual([
			'breakdown',
			'object_table'
		]);
	});

	it('handles messages without refs', () => {
		expect(widgetsFromRefs(undefined)).toEqual([]);
		expect(widgetsFromRefs(null)).toEqual([]);
	});
});

describe('widgetQueryFromRefs', () => {
	it('reads the query a stored click ran', () => {
		const query = { model: 'incident', status: ['closed'] };
		expect(widgetQueryFromRefs([{ source: 'widget_query', query }])).toEqual(query);
	});

	it('is nothing for a typed message or a query that cannot run', () => {
		expect(widgetQueryFromRefs([])).toBeUndefined();
		expect(widgetQueryFromRefs(null)).toBeUndefined();
		expect(widgetQueryFromRefs([{ source: 'query_meta', page: 1 }])).toBeUndefined();
		expect(widgetQueryFromRefs([{ source: 'widget_query', query: { page: 2 } }])).toBeUndefined();
		expect(widgetQueryFromRefs([{ source: 'widget_query' }])).toBeUndefined();
	});
});

describe('isPlatformAnswer', () => {
	it('is set by the marker ref only', () => {
		const widgetRef: any = { source: 'widget', ...table };
		expect(isPlatformAnswer([widgetRef, { source: 'platform_answer' } as any])).toBe(true);
		expect(isPlatformAnswer([widgetRef])).toBe(false);
		expect(isPlatformAnswer(undefined)).toBe(false);
	});
});

describe('drillQuery', () => {
	const base = { model: 'applied_control', domain: 'IT' };

	it('narrows the query of the widget with the filter of the bar', () => {
		expect(drillQuery(base, { status: ['to_do'] })).toEqual({
			model: 'applied_control',
			domain: 'IT',
			status: ['to_do']
		});
	});

	it('needs a filter and a query to run again', () => {
		expect(drillQuery(base, undefined)).toBeNull();
		expect(drillQuery({}, { status: ['to_do'] })).toBeNull();
	});

	it('does not replace a risk level filter of another rating', () => {
		const risks = { model: 'risk_scenario', risk_level: ['High'] };
		const residual = { risk_level: ['Low'], risk_level_scope: 'residual' };
		// the widget was filtered on the current level: a residual bar cannot be added to it
		expect(drillQuery(risks, residual)).toBeNull();
		expect(drillQuery({ model: 'risk_scenario' }, residual)).toEqual({
			model: 'risk_scenario',
			...residual
		});
	});

	it('does not widen a risk level filter of the same rating', () => {
		const bar = { risk_level: ['High'], risk_level_scope: 'current', risk_level_exact: true };
		// "H" is matched loosely, per matrix: it may select fewer scenarios than
		// the label of the bar, which would replace it
		expect(drillQuery({ model: 'risk_scenario', risk_level: ['H'] }, bar)).toBeNull();
		expect(drillQuery({ model: 'risk_scenario', risk_level: 'High' }, bar)).toBeNull();
		// exact labels of the same rating: the bar is one of them, the click narrows
		const exact = {
			model: 'risk_scenario',
			domain: 'IT',
			risk_level: ['High', 'Medium'],
			risk_level_exact: true
		};
		expect(drillQuery(exact, bar)).toEqual({ ...exact, ...bar });
		expect(drillQuery(exact, { ...bar, risk_level: ['Low'] })).toBeNull();
		expect(drillQuery({ ...exact, risk_level_scope: 'residual' }, bar)).toBeNull();
	});
});

describe('pageQuery', () => {
	it('is the same query on another page', () => {
		expect(pageQuery({ model: 'incident', status: ['new'] }, 3)).toEqual({
			model: 'incident',
			status: ['new'],
			page: 3
		});
		expect(pageQuery({}, 2)).toBeNull();
	});
});
