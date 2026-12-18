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
	folder?: { id: string } | string | null;
	/** Folders the definition applies to. Only set when another definition shares its key. */
	scope_folder_ids?: string[];
}

const isChoice = (def: CustomFieldDef) =>
	def.field_type === 'choice' || def.field_type === 'multi_choice';

const folderIdOf = (def: CustomFieldDef) =>
	typeof def.folder === 'string' ? def.folder : def.folder?.id;

/** Choice definitions grouped by key. A `Map`, as a key may be named like an Object property. */
function choiceDefsByKey(defs: CustomFieldDef[]): Map<string, CustomFieldDef[]> {
	const byKey = new Map<string, CustomFieldDef[]>();
	for (const def of defs) {
		if (!isChoice(def)) continue;
		const group = byKey.get(def.key);
		if (group) group.push(def);
		else byKey.set(def.key, [def]);
	}
	return byKey;
}

/** Whether some choice key is defined in more than one domain, each with its own labels. */
export function hasSharedChoiceKeys(defs: CustomFieldDef[]): boolean {
	return [...choiceDefsByKey(defs).values()].some((group) => group.length > 1);
}

/** A folder of the `org_tree` endpoint, with its sub-folders nested inside. */
export interface FolderTreeNode {
	uuid: string;
	children?: FolderTreeNode[];
}

/** Map every folder of an `org_tree` response to its parent's id (`null` for the root). */
export function folderParentsFromTree(tree: FolderTreeNode | null): Map<string, string | null> {
	const parents = new Map<string, string | null>();
	const visit = (node: FolderTreeNode, parentId: string | null) => {
		parents.set(node.uuid, parentId);
		for (const child of node.children ?? []) visit(child, node.uuid);
	};
	if (tree?.uuid) visit(tree, null);
	return parents;
}

/**
 * Give each definition sharing its key with another one the ids of the folders it applies to
 * (its own folder and everything below), so a row can be matched to its own definition.
 * `parents` maps a folder id to its parent's.
 */
export function scopeSharedChoiceDefs(
	defs: CustomFieldDef[],
	parents: Map<string, string | null>
): CustomFieldDef[] {
	const shared = new Set(
		[...choiceDefsByKey(defs).values()].filter((group) => group.length > 1).flat()
	);
	if (!shared.size) return defs;
	const scopes = new Map<string, string[]>();
	for (const folderId of parents.keys()) {
		const seen = new Set<string>();
		let current: string | null | undefined = folderId;
		while (current && !seen.has(current)) {
			seen.add(current);
			const scope = scopes.get(current);
			if (scope) scope.push(folderId);
			else scopes.set(current, [folderId]);
			current = parents.get(current);
		}
	}
	return defs.map((def) =>
		shared.has(def) ? { ...def, scope_folder_ids: scopes.get(folderIdOf(def) ?? '') ?? [] } : def
	);
}

/**
 * Build the function flattening a row's `custom_fields` to top-level `cf__<key>` cells for the
 * table. Choice values are stored as slugs: they are resolved to their label, as the detail view
 * does; a value matching no choice is shown as stored.
 *
 * Sibling domains may define the same key with different labels. The definition applying to the
 * row's folder wins. When it cannot be told, a label is used only if every definition of the key
 * has the choice and agrees on its label: a row never gets another domain's label.
 */
export function customFieldFlattener(
	defs: CustomFieldDef[] = []
): (values: Record<string, unknown>, folderId?: string) => Record<string, unknown> {
	const byKey = choiceDefsByKey(defs);
	const labelOf = (def: CustomFieldDef, value: string) =>
		def.choices?.find((choice) => choice.value === value)?.label_localized;

	const resolve = (key: string, value: unknown, folderId?: string) => {
		if (typeof value !== 'string') return value;
		const candidates = byKey.get(key);
		if (!candidates) return value;
		const applicable = folderId
			? candidates.find(
					(def) => folderIdOf(def) === folderId || def.scope_folder_ids?.includes(folderId)
				)
			: undefined;
		if (applicable) return labelOf(applicable, value) ?? value;
		// A definition without this choice counts as a disagreement: the row may belong to it.
		const labels = new Set(candidates.map((def) => labelOf(def, value)));
		return labels.size === 1 ? ([...labels][0] ?? value) : value;
	};

	return (values, folderId) => {
		const flat: Record<string, unknown> = {};
		for (const [key, value] of Object.entries(values)) {
			flat[`cf__${key}`] = Array.isArray(value)
				? value.map((item) => resolve(key, item, folderId))
				: resolve(key, value, folderId);
		}
		return flat;
	};
}
