import { safeTranslate } from '#lib/utils/i18n.js';
import type { WidgetHeaderFields } from '../types';

/**
 * Fields whose values are not choice labels: names typed by users (a domain,
 * an entity, the level of a matrix), dates, ranks. Keep in step with the
 * columns of `_serialize_objects` and the series of `_build_summary`
 * (backend/chat/orm_query.py).
 */
const VERBATIM_FIELDS = new Set([
	'folder',
	'supports',
	'supported_by',
	'tier',
	'entity',
	'eta',
	'expiry_date',
	'priority'
]);

/**
 * A cell or a bar label in the user's language. Only choice labels are
 * translated: a domain named "NO" is a name, not the word.
 */
export function valueLabel(field: string, value: string): string {
	return VERBATIM_FIELDS.has(field) || field.endsWith('_risk_level') ? value : safeTranslate(value);
}

/**
 * The model's name in the user's language. The list path is its message key
 * (`/applied-controls` -> `appliedControls`); the backend title is the fallback.
 */
export function widgetTitle(widget: WidgetHeaderFields): string {
	const slug = widget.list_url.replace(/^\//, '');
	if (!slug) return widget.title;
	const translated = safeTranslate(slug);
	return translated === slug ? widget.title : translated;
}
