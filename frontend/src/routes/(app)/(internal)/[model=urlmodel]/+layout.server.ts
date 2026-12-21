import { listViewFields } from '#lib/utils/table.js';
import { type TableSource } from '#lib/components/ModelTable/types.js';
import { urlParamModelVerboseName, urlParamModelDescriptionKey } from '#lib/utils/crud.js';
import {
	CUSTOM_FIELD_HOST_MODELS,
	folderParentsFromTree,
	hasSharedChoiceKeys,
	scopeSharedChoiceDefs,
	type CustomFieldDef,
	type FolderTreeNode
} from '#lib/utils/customFields.js';
import { BASE_API_URL } from '#lib/utils/constants.js';
import { fetchAllPages } from '#lib/utils/pagination.js';

export const load = async ({ fetch, params }) => {
	// Full column superset (defaults + optional), unfiltered: ModelTable strips flag-disabled
	// columns client-side and can only narrow the head, never re-add a column.
	const base = listViewFields[params.model];
	const head = base ? [...base.head, ...(base.optionalFields?.head ?? [])] : [];
	const body = base ? [...base.body, ...(base.optionalFields?.body ?? [])] : [];
	const headData: Record<string, string> = body.reduce((obj, key, index) => {
		obj[key] = head[index];
		return obj;
	}, {});

	// `description` is a standard field on most objects — offer it as an opt-in column
	// (off by default) wherever a model doesn't already surface it. A model without one
	// opts out, so the picker never offers a column that can only be blank.
	if (base && base.hasDescription !== false && !body.includes('description')) {
		headData['description'] = 'description';
	}

	// Custom-field definitions drive both opt-in table columns and dynamic filters.
	let customFields: CustomFieldDef[] = [];
	const contentType = CUSTOM_FIELD_HOST_MODELS[params.model];
	if (contentType) {
		customFields = await fetchAllPages<CustomFieldDef>(
			fetch,
			`${BASE_API_URL}/custom-fields/?model=${contentType}`
		).catch(() => []);
		// Sibling domains may give the same key different choice labels: the table needs the
		// folder tree to tell which definition applies to a row.
		if (hasSharedChoiceKeys(customFields)) {
			// One request, whatever the number of folders.
			const tree: FolderTreeNode | null = await fetch(
				`${BASE_API_URL}/folders/org_tree/?include_perimeters=false&include_enclaves=true`
			)
				.then((res) => (res.ok ? res.json() : null))
				.catch(() => null);
			customFields = scopeSharedChoiceDefs(customFields, folderParentsFromTree(tree));
		}
		// Visible fields become opt-in columns (offered in the picker, off by default).
		for (const def of customFields) {
			if (def.visible) headData[`cf__${def.key}`] = def.label_localized;
		}
	}

	const table: TableSource = {
		head: headData,
		body: [],
		meta: []
	};

	return {
		table,
		customFields,
		modelVerboseName: urlParamModelVerboseName(params.model),
		modelDescriptionKey: urlParamModelDescriptionKey(params.model)
	};
};
