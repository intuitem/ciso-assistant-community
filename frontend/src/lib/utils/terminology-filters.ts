import { safeTranslate } from '#lib/utils/i18n.js';
import { getLocale } from '#paraglide/runtime.js';

export interface TerminologyValue {
	id: string;
	name: string;
	field_path: string;
	description?: string | null;
	translated_name?: string;
	translations?: Record<string, unknown> | null;
	hexcolor: string;
	order: number;
	is_visible: boolean;
	builtin: boolean;
}

export type OriginFilter = 'all' | 'builtin' | 'custom';
export type VisibilityFilter = 'all' | 'visible' | 'hidden';

export interface TerminologyFilters {
	query: string;
	origin: OriginFilter;
	visibility: VisibilityFilter;
}

// Built-ins fall back to the message catalog when the locale has no stored translation.
export function terminologyLabel(t: TerminologyValue) {
	if (t.builtin) {
		return t.translations?.[getLocale()] ? (t.translated_name ?? t.name) : safeTranslate(t.name);
	}
	return t.translations && Object.keys(t.translations).length
		? (t.translated_name ?? t.name)
		: t.name;
}

export const normalize = (value: string) =>
	value
		.normalize('NFD')
		.replace(/\p{Diacritic}/gu, '')
		.toLowerCase()
		.trim();

export const isFiltering = (f: TerminologyFilters) =>
	normalize(f.query) !== '' || f.origin !== 'all' || f.visibility !== 'all';

export function passesFlags(t: TerminologyValue, f: TerminologyFilters) {
	if (f.origin === 'builtin' && !t.builtin) return false;
	if (f.origin === 'custom' && t.builtin) return false;
	if (f.visibility === 'visible' && !t.is_visible) return false;
	if (f.visibility === 'hidden' && t.is_visible) return false;
	return true;
}

export function matchesQuery(t: TerminologyValue, query: string) {
	const q = normalize(query);
	if (!q) return true;
	return [terminologyLabel(t), t.name, t.description ?? ''].some((v) => normalize(v).includes(q));
}
