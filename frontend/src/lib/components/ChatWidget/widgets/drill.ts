import type { WidgetQuery } from '../types';

const levelScope = (query: WidgetQuery) => query.risk_level_scope ?? 'current';
const levels = (query: WidgetQuery) => [query.risk_level].flat();

/**
 * The widget's query narrowed by one more filter, or null when the two cannot
 * be combined into a query that selects exactly what was clicked.
 */
export function drillQuery(base: WidgetQuery, filter?: WidgetQuery): WidgetQuery | null {
	if (!filter || typeof base.model !== 'string') return null;
	// One risk-level filter per query: the bar's replaces the one the widget was
	// built with. That narrows only when the widget already selects exact labels
	// of the same rating and the bar is one of them. A bar of another rating, or
	// one over a loosely matched term ("H" may name a level of one matrix where
	// the bar's label names one in each), would widen the answer.
	if (base.risk_level && filter.risk_level) {
		const narrows =
			base.risk_level_exact === true &&
			levelScope(filter) === levelScope(base) &&
			levels(filter).every((label) => levels(base).includes(label));
		if (!narrows) return null;
	}
	return { ...base, ...filter };
}

/** The same query on another page. */
export function pageQuery(base: WidgetQuery, page: number): WidgetQuery | null {
	return typeof base.model === 'string' ? { ...base, page } : null;
}
