import {
	PUBLIC_BACKEND_API_URL,
	PUBLIC_DEFAULT_LANGUAGE,
	PUBLIC_BACKEND_API_EXPOSED_URL
} from '$app/env/public';

import { IS_ENTERPRISE as _IS_ENTERPRISE } from '$app/env/public';

/** `true` if the app runs in enterprise edition, `false` otherwise.
 *
 * Used to hide (enterprise edition)-only feature from the community edition. */
export const IS_ENTERPRISE = _IS_ENTERPRISE === 'enterprise';

const rawBackendApiUrl = PUBLIC_BACKEND_API_URL ?? 'http://localhost:8000/api';

// Strip default ports so this matches request.url in handleFetch's startsWith check (issue #4422).
export const BASE_API_URL = (() => {
	try {
		return new URL(rawBackendApiUrl).href.replace(/\/$/, '');
	} catch {
		return rawBackendApiUrl;
	}
})();

export const DEFAULT_LANGUAGE = PUBLIC_DEFAULT_LANGUAGE ?? 'en';
export const ALLAUTH_API_URL = `${BASE_API_URL}/_allauth/app/v1`;
export const BACKEND_API_EXPOSED_URL = PUBLIC_BACKEND_API_EXPOSED_URL ?? BASE_API_URL;

export const complianceResultColorMap: { [key: string]: string } = {
	not_assessed: '#d1d5db',
	partially_compliant: '#fde047',
	non_compliant: '#f87171',
	compliant: '#86efac',
	not_applicable: '#475569'
};

export const complianceResultTailwindColorMap: { [key: string]: string } = {
	not_assessed: 'bg-surface-300-700',
	partially_compliant: 'bg-yellow-300 dark:bg-yellow-600',
	non_compliant: 'bg-red-300 dark:bg-red-800',
	compliant: 'bg-green-300 dark:bg-green-700',
	not_applicable: 'bg-slate-600 text-white'
};

export const postureResultTailwindColorMap: { [key: string]: string } = {
	pass: 'bg-green-300 dark:bg-green-700',
	fail: 'bg-red-300 dark:bg-red-800',
	error: 'bg-amber-300 dark:bg-amber-600',
	not_applicable: 'bg-slate-600 text-white',
	not_checked: 'bg-surface-300-700'
};

export const complianceStatusColorMap: { [key: string]: string } = {
	to_do: '#9ca3af',
	in_progress: '#f59e0b',
	in_review: '#3b82f6',
	done: '#86efac'
};

export const complianceStatusTailwindColorMap = {
	to_do: 'bg-surface-400-600',
	in_progress: 'bg-amber-500 dark:bg-amber-600',
	in_review: 'bg-blue-500',
	done: 'bg-green-300 dark:bg-green-700'
};

export const extendedResultColorMap: { [key: string]: string } = {
	not_set: '#d1d5db',
	major_nonconformity: '#dc2626',
	minor_nonconformity: '#f97316',
	observation_sensitive_point: '#eab308',
	opportunity_for_improvement: '#3b82f6',
	good_practice: '#22c55e'
};

// Semantic color map used by dashboard breakdown widgets (pie/donut/bar/table).
// Keys are lowercased and matched verbatim against breakdown keys returned by the backend.
// When a breakdown key is not found here, the chart falls back to DEFAULT_BREAKDOWN_PALETTE.
export const breakdownSemanticColorMap: { [key: string]: string } = {
	// Compliance results
	not_assessed: '#d1d5db',
	partially_compliant: '#fde047',
	non_compliant: '#f87171',
	compliant: '#86efac',
	not_applicable: '#475569',
	// Compliance / task / generic statuses
	to_do: '#9ca3af',
	in_progress: '#f59e0b',
	in_review: '#3b82f6',
	done: '#86efac',
	// Applied control statuses. '--' is AppliedControl.Status.UNDEFINED, the field
	// default, so it is usually the largest series: keep it muted so the statuses
	// that carry the signal stay legible next to it.
	'--': '#cbd5e1',
	active: '#22c55e',
	on_hold: '#a855f7',
	degraded: '#f97316',
	deprecated: '#64748b',
	// Severity (findings, incidents, vulnerabilities, exceptions)
	critical: '#dc2626',
	high: '#ea580c',
	medium: '#ca8a04',
	low: '#2563eb',
	info: '#64748b',
	undefined: '#475569',
	// Risk treatment
	open: '#9ca3af',
	mitigate: '#3b82f6',
	accept: '#fde047',
	avoid: '#a855f7',
	transfer: '#06b6d4',
	// Extended results (audits)
	major_nonconformity: '#dc2626',
	minor_nonconformity: '#f97316',
	observation: '#eab308',
	opportunity_for_improvement: '#3b82f6',
	good_practice: '#22c55e'
};

// Vulnerability statuses (raw values): solid and soft for the treemap filters,
// outline for the badge on a vulnerability's page. Class names are written out
// in full because Tailwind only generates the classes it finds in the source.
export const VULNERABILITY_STATUS_COLORS: Record<
	string,
	{ solid: string; soft: string; outline: string }
> = {
	potential: {
		solid: 'bg-yellow-500 text-white border-yellow-600 hover:bg-yellow-600',
		soft: 'bg-yellow-50 text-yellow-400 border-yellow-200 hover:bg-yellow-100',
		outline:
			'bg-yellow-50 text-yellow-800 border-yellow-400 dark:bg-yellow-950 dark:text-yellow-200 dark:border-yellow-600'
	},
	exploitable: {
		solid: 'bg-red-500 dark:bg-red-600 text-white border-red-600 hover:bg-red-600',
		soft: 'bg-red-50 text-red-400 border-red-200 hover:bg-red-100',
		outline:
			'bg-red-50 text-red-800 border-red-400 dark:bg-red-950 dark:text-red-200 dark:border-red-600'
	},
	mitigated: {
		solid: 'bg-blue-500 dark:bg-blue-600 text-white border-blue-600 hover:bg-blue-600',
		soft: 'bg-blue-50 text-blue-400 border-blue-200 hover:bg-blue-100',
		outline:
			'bg-blue-50 text-blue-800 border-blue-400 dark:bg-blue-950 dark:text-blue-200 dark:border-blue-600'
	},
	fixed: {
		solid: 'bg-green-500 dark:bg-green-600 text-white border-green-600 hover:bg-green-600',
		soft: 'bg-green-50 text-green-400 border-green-200 hover:bg-green-100',
		outline:
			'bg-green-50 text-green-800 border-green-400 dark:bg-green-950 dark:text-green-200 dark:border-green-600'
	},
	not_exploitable: {
		solid: 'bg-teal-500 dark:bg-teal-600 text-white border-teal-600 hover:bg-teal-600',
		soft: 'bg-teal-50 text-teal-400 border-teal-200 hover:bg-teal-100',
		outline:
			'bg-teal-50 text-teal-800 border-teal-400 dark:bg-teal-950 dark:text-teal-200 dark:border-teal-600'
	},
	unaffected: {
		solid: 'bg-emerald-500 dark:bg-emerald-600 text-white border-emerald-600 hover:bg-emerald-600',
		soft: 'bg-emerald-50 text-emerald-400 border-emerald-200 hover:bg-emerald-100',
		outline:
			'bg-emerald-50 text-emerald-800 border-emerald-400 dark:bg-emerald-950 dark:text-emerald-200 dark:border-emerald-600'
	},
	'--': {
		solid: 'bg-surface-950-50 text-surface-50-950 border-surface-600-400 hover:bg-surface-800-200',
		soft: 'bg-surface-50-950 text-surface-400-600 border-surface-200-800 hover:bg-surface-100-900',
		outline: 'bg-surface-50-950 text-surface-700-300 border-surface-300-700'
	}
};

// Fallback palette for breakdown keys not in breakdownSemanticColorMap.
// Picked for color-blind friendliness and reasonable contrast against light backgrounds.
export const DEFAULT_BREAKDOWN_PALETTE: string[] = [
	'#3b82f6',
	'#a855f7',
	'#22c55e',
	'#f97316',
	'#eab308',
	'#06b6d4',
	'#ec4899',
	'#84cc16',
	'#0ea5e9',
	'#f43f5e',
	'#8b5cf6',
	'#14b8a6'
];

export function resolveBreakdownColor(key: string, index = 0): string {
	if (!key) return DEFAULT_BREAKDOWN_PALETTE[index % DEFAULT_BREAKDOWN_PALETTE.length];
	const normalized = String(key).toLowerCase().trim();
	if (normalized in breakdownSemanticColorMap) {
		return breakdownSemanticColorMap[normalized];
	}
	return DEFAULT_BREAKDOWN_PALETTE[index % DEFAULT_BREAKDOWN_PALETTE.length];
}

export const MONTH_LIST = [
	'January',
	'February',
	'March',
	'April',
	'May',
	'June',
	'July',
	'August',
	'September',
	'October',
	'November',
	'December'
];

export const TODAY = new Date();

export const UUID_REGEX = '([0-9a-f]{8}\\-[0-9a-f]{4}\\-[0-9a-f]{4}\\-[0-9a-f]{4}\\-[0-9a-f]{12})';
export const UUID_LIST_REGEX = new RegExp(`^${UUID_REGEX}(,${UUID_REGEX})*$`);

export const LOCALE_DISPLAY_MAP = {
	en: '🇬🇧 English',
	fr: '🇫🇷 Français',
	de: '🇩🇪 Deutsch',
	es: '🇪🇸 Español',
	it: '🇮🇹 Italiano',
	nl: '🇳🇱 Nederlands',
	pt: '🇵🇹 Português',
	pl: '🇵🇱 Polski',
	ro: '🇷🇴 Română',
	ar: '🇸🇦 العربية',
	cs: '🇨🇿 Český',
	sv: '🇸🇪 Svenska',
	id: '🇮🇩 Bahasa Indonesia',
	da: '🇩🇰 Dansk',
	uk: '🇺🇦 Українська',
	el: '🇬🇷 Ελληνικά',
	tr: '🇹🇷 Türkçe',
	hr: '🇭🇷 Hrvatski',
	zh: '🇨🇳 简体中文',
	lt: '🇱🇹 Lietuvių',
	ko: '🇰🇷 한국어',
	et: '🇪🇪 Eesti',
	sk: '🇸🇰 Slovenčina',
	sl: '🇸🇮 Slovenščina',
	nb: '🇳🇴 Norsk bokmål',
	hu: '🇭🇺 Magyar'
};

export const ISO_8601_REGEX =
	/^([+-]?\d{4}(?!\d{2}\b))((-?)((0[1-9]|1[0-2])(\3([12]\d|0[1-9]|3[01]))?|W([0-4]\d|5[0-2])(-?[1-7])?|(00[1-9]|0[1-9]\d|[12]\d{2}|3([0-5]\d|6[1-6])))([T\s]((([01]\d|2[0-3])((:?)[0-5]\d)?|24:?00)([.,]\d+(?!:))?)?(\17[0-5]\d([.,]\d+)?)?([zZ]|([+-])([01]\d|2[0-3]):?([0-5]\d)?)?)?)?$/;

/**
 * Fields rendered as localised dates when their value is an ISO 8601 string. The regex
 * alone is not the test: some ISO values stay verbatim, so the field must be declared
 * too. Union of the two lists ModelTable and DetailView used to keep separately.
 */
export const DATE_FIELDS_TO_FORMAT = [
	'accepted_at',
	'as_of',
	'authority_notified_on',
	'closed_at',
	'closing_date',
	'commission_date',
	'created_at',
	'date_joined',
	'detected_at',
	'discovered_on',
	'due_date',
	'end_date',
	'eta',
	'expiration_date',
	'expiry_date',
	'exploited_date_added',
	'last_assessment_date',
	'last_refresh',
	'nis2_early_warning_at',
	'nis2_final_report_at',
	'nis2_notification_at',
	'occurred_at',
	'published_date',
	'read_at',
	'rejected_at',
	'remediated_at',
	'reported_at',
	'requested_on',
	'resolved_at',
	'reviewed_at',
	'revoked_at',
	'start_date',
	'subjects_notified_on',
	'target_treatment_date',
	'timestamp',
	'updated_at',
	'validation_deadline'
];

export const SECURITY_OBJECTIVE_SCALE_MAP = {
	'1-3': ['1', '2', '3', '3', '3'],
	'0-3': ['0', '1', '2', '3', '3'],
	'0-4': ['0', '1', '2', '3', '4'],
	'1-4': ['1', '2', '3', '4', '4'],
	'1-5': ['1', '2', '3', '4', '5'],
	'FIPS-199': ['low', 'moderate', 'moderate', 'high', 'high']
};

// GDPR Art. 9 + Art. 10 categories, mirrors PersonalData.SENSITIVE_CATEGORIES (backend forces is_sensitive on save)
export const SENSITIVE_PERSONAL_DATA_CATEGORIES = new Set([
	'privacy_health_data',
	'privacy_genetic_data',
	'privacy_biometric_data',
	'privacy_racial_ethnic_origin',
	'privacy_political_opinions',
	'privacy_religious_beliefs',
	'privacy_trade_union_membership',
	'privacy_sexual_orientation',
	'privacy_sex_life_data',
	'privacy_criminal_records'
]);
