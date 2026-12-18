import { fetchAllPages } from '#lib/utils/pagination.js';

export interface ObjectReferenceFilterOption {
	id: string;
	label: string;
}

export interface ObjectReferenceFilterOptions {
	folders: ObjectReferenceFilterOption[];
	labels: ObjectReferenceFilterOption[];
}

let cached: Promise<ObjectReferenceFilterOptions> | null = null;

/** Folders and filtering labels offered by object-reference question filters.
 *  Cached across question editors: a form can have many reference questions.
 *  A failed load is dropped from the cache so the next editor retries. */
export function loadObjectReferenceFilterOptions(): Promise<ObjectReferenceFilterOptions> {
	if (!cached) {
		const pending = Promise.all([
			fetchAllPages<Record<string, unknown>>(fetch, '/folders?ordering=name'),
			fetchAllPages<Record<string, unknown>>(fetch, '/filtering-labels?ordering=label')
		]).then(([folders, labels]) => ({
			folders: folders
				.map((folder) => ({
					id: String(folder.id ?? ''),
					label: String(folder.str ?? folder.name ?? folder.id ?? '')
				}))
				.filter((folder) => folder.id),
			labels: labels
				.map((label) => ({
					id: String(label.id ?? ''),
					label: String(label.label ?? label.id ?? '')
				}))
				.filter((label) => label.id)
		}));
		cached = pending;
		pending.catch(() => {
			if (cached === pending) cached = null;
		});
	}
	return cached;
}
