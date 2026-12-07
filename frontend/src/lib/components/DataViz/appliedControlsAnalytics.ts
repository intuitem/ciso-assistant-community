import { m } from '#paraglide/messages.js';
import { safeTranslate } from '#lib/utils/i18n.js';

/** Bucket key the backend uses for an unset choice. */
export const UNSET_KEY = '_unset';
/** Query value that selects an unset choice on nullable filters. */
export const UNSET_FILTER_VALUE = '--';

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
