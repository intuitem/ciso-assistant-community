import { safeTranslate } from '#lib/utils/i18n.js';
import { terminologyLabel, type TerminologyValue } from '#lib/utils/terminology-filters.js';

export type RiskAxis = 'probability' | 'impact';

const TERM_FIELDS: Record<RiskAxis, string> = {
	probability: 'likelihood_terminology',
	impact: 'impact_terminology'
};

/** Label of an axis term: an API term object, or a term name from library content. */
export function termLabel(term: unknown): string | undefined {
	if (!term) return undefined;
	if (typeof term === 'string') return safeTranslate(term);
	const t = term as TerminologyValue & { str?: string };
	return terminologyLabel({ ...t, translated_name: t.str ?? t.translated_name });
}

/** The matrix's own label for an axis, or undefined so callers keep their default. */
export function riskAxisTerm(matrix: unknown, axis: RiskAxis): string | undefined {
	return termLabel((matrix as Record<string, unknown> | null | undefined)?.[TERM_FIELDS[axis]]);
}
