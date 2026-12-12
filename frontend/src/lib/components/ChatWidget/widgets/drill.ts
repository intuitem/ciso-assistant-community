import type { WidgetQuery } from '../types';

/**
 * The widget's query narrowed by one more filter, or null when the two cannot
 * be combined into a query that selects exactly what was clicked.
 */
export function drillQuery(base: WidgetQuery, filter?: WidgetQuery): WidgetQuery | null {
	if (!filter || typeof base.model !== 'string') return null;
	// one risk-level filter per query: a bar of another rating scope would
	// replace the one the widget was built with, and widen the answer
	const baseScope = base.risk_level ? (base.risk_level_scope ?? 'current') : undefined;
	if (baseScope && filter.risk_level && filter.risk_level_scope !== baseScope) return null;
	return { ...base, ...filter };
}

/** The same query on another page. */
export function pageQuery(base: WidgetQuery, page: number): WidgetQuery | null {
	return typeof base.model === 'string' ? { ...base, page } : null;
}
