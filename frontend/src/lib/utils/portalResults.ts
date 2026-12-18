import { safeTranslate } from '#lib/utils/i18n.js';

// Compliance result breakdown shared by the framework tile and the snapshot drill-down.
export const RESULT_META = [
	{ key: 'compliant', label: 'compliant', color: '#86efac' },
	{ key: 'partially_compliant', label: 'partiallyCompliant', color: '#fde047' },
	{ key: 'non_compliant', label: 'nonCompliant', color: '#f87171' },
	{ key: 'not_applicable', label: 'notApplicable', color: '#475569' },
	{ key: 'not_assessed', label: 'notAssessed', color: '#d1d5db' }
] as const;

export const RESULT_BY_KEY: Record<string, { label: string; color: string }> = Object.fromEntries(
	RESULT_META.map((r) => [r.key, { label: r.label, color: r.color }])
);

export const donutValues = (summary: Record<string, any> | undefined) =>
	RESULT_META.map((r) => ({
		name: safeTranslate(r.label),
		value: summary?.[r.key] ?? 0,
		itemStyle: { color: r.color }
	})).filter((v) => v.value > 0);

/** Share of compliant requirements, leaving out the ones that are not applicable. */
export const applicableCompliance = (summary: Record<string, any> | undefined) => {
	const compliant: number = summary?.compliant ?? 0;
	const total = RESULT_META.filter((r) => r.key !== 'not_applicable').reduce(
		(n, r) => n + (summary?.[r.key] ?? 0),
		0
	);
	if (!total) return null;
	const percent = Math.round((compliant / total) * 100);
	// Never round up to 100% while a requirement is missing.
	return { compliant, total, percent: compliant < total ? Math.min(percent, 99) : 100 };
};
