// Custom-field host url models → their backend app_label.model.
// Mirrors the explicit opt-in set of CustomFieldsMixin hosts on the backend.
// Kept component-free so it is safe to import from server load functions.
export const CUSTOM_FIELD_HOST_MODELS: Record<string, string> = {
	assets: 'core.asset',
	'applied-controls': 'core.appliedcontrol',
	'entity-assessments': 'tprm.entityassessment',
	policies: 'core.appliedcontrol',
	projects: 'pmbok.project',
	'security-exceptions': 'core.securityexception'
};

export interface CustomFieldChoice {
	value: string;
	label_localized: string;
}

export interface CustomFieldDef {
	id: string;
	key: string;
	label_localized: string;
	help_text_localized?: string;
	field_type: string;
	visible?: boolean;
	filterable?: boolean;
	choices: CustomFieldChoice[];
}

/**
 * Flatten a row's `custom_fields` to top-level `cf__<key>` cells for the table.
 * Choice values are stored as slugs: resolve them to their label, as the detail view does.
 * A key can be defined in several domains, so labels are looked up across every definition
 * sharing it; a value with no matching choice is shown as stored.
 */
export function flattenCustomFields(
	values: Record<string, unknown>,
	defs: CustomFieldDef[] = []
): Record<string, unknown> {
	const labels: Record<string, Map<string, string>> = {};
	for (const def of defs) {
		if (def.field_type !== 'choice' && def.field_type !== 'multi_choice') continue;
		const byValue = (labels[def.key] ??= new Map());
		for (const choice of def.choices ?? []) {
			if (!byValue.has(choice.value)) byValue.set(choice.value, choice.label_localized);
		}
	}
	const resolve = (key: string, value: unknown) =>
		typeof value === 'string' ? (labels[key]?.get(value) ?? value) : value;

	const flat: Record<string, unknown> = {};
	for (const [key, value] of Object.entries(values)) {
		flat[`cf__${key}`] = Array.isArray(value)
			? value.map((item) => resolve(key, item))
			: resolve(key, value);
	}
	return flat;
}
