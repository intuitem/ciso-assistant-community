/**
 * Boolean display polarity configuration.
 *
 * - "positive": true = green, false = gray (default)
 * - "warning": true = orange, false = gray
 * - "warning_when_false": true = green, false = orange
 * - "warning_when_false_blank": true = empty, false = orange
 * - "neutral": true = gray, false = gray
 *
 * Lookup order: "urlmodel:field" first, then "field" as global fallback.
 * Only fields with non-default polarity need to be listed here.
 */

export type BooleanPolarity =
	'positive' | 'warning' | 'warning_when_false' | 'warning_when_false_blank' | 'neutral';

const POLARITY_MAP: Map<string, BooleanPolarity> = new Map([
	// Global defaults (apply unless overridden by a model-specific entry)
	['is_sensitive', 'warning'],
	['is_third_party', 'warning'],
	['keep_local_login', 'warning'],
	['has_mfa_enabled', 'warning_when_false'],
	['is_active', 'warning_when_false'],
	['is_visible', 'warning_when_false'],
	['is_business_function', 'warning'],
	['is_internet_facing', 'warning'],
	['is_crown_jewel', 'warning'],
	['is_intragroup', 'warning'],
	['dpia_required', 'warning'],
	['has_sensitive_personal_data', 'warning'],
	['dora_exclude', 'warning'],
	['storage_of_data', 'warning'],
	['is_locked', 'warning'],
	['is_actively_exploited', 'warning'],
	['is_breached', 'warning'],
	['is_enabled', 'warning_when_false'],
	['recovery_documented', 'warning_when_false'],
	['recovery_tested', 'warning_when_false'],
	['recovery_targets_met', 'warning_when_false'],
	['within_tolerance', 'warning_when_false'],

	// Model-specific overrides — use "urlmodel:field" format, e.g.:
	// ['contracts:is_active', 'warning'],

	// Unread is the loud state; a handled row says nothing rather than saying "green".
	['notifications:is_read', 'warning_when_false_blank']
]);

export function getBooleanPolarity(fieldName: string, urlModel?: string): BooleanPolarity {
	if (urlModel) {
		const modelSpecific = POLARITY_MAP.get(`${urlModel}:${fieldName}`);
		if (modelSpecific) return modelSpecific;
	}
	return POLARITY_MAP.get(fieldName) ?? 'positive';
}

/**
 * Returns the icon class and color class for a boolean value given its field name.
 */
export function booleanDisplay(
	value: boolean,
	fieldName: string,
	urlModel?: string
): { icon: string; colorClass: string } {
	const polarity = getBooleanPolarity(fieldName, urlModel);

	if (value) {
		if (polarity === 'warning_when_false_blank') {
			return { icon: 'fa-regular fa-circle', colorClass: 'text-gray-400' };
		}
		if (polarity === 'warning') {
			return { icon: 'fa-solid fa-circle', colorClass: 'text-orange-500' };
		}
		if (polarity === 'neutral') {
			return { icon: 'fa-solid fa-circle', colorClass: 'text-gray-400' };
		}
		return { icon: 'fa-solid fa-circle', colorClass: 'text-green-500' };
	}

	// value is false
	if (polarity === 'warning_when_false' || polarity === 'warning_when_false_blank') {
		return { icon: 'fa-solid fa-circle', colorClass: 'text-orange-500' };
	}
	return { icon: 'fa-regular fa-circle', colorClass: 'text-gray-400' };
}

/**
 * Fields whose value has no effect on some rows: shown greyed out there.
 * Keyed like POLARITY_MAP entries, "urlmodel:field".
 */
const INEFFECTIVE_MAP: Map<string, (row: Record<string, any>) => boolean> = new Map([
	// Third parties can never use personal access tokens, whatever the flag says.
	['users:can_use_pat', (row) => row.is_third_party === true]
]);

export function isBooleanIneffective(
	fieldName: string,
	urlModel: string | undefined,
	row: Record<string, any> | undefined
): boolean {
	if (!urlModel || !row) return false;
	return INEFFECTIVE_MAP.get(`${urlModel}:${fieldName}`)?.(row) ?? false;
}
