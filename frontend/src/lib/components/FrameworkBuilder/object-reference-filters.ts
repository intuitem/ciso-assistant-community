export interface ObjectReferenceFilterOption {
	id: string;
	label: string;
}

export interface ObjectReferenceFilterOptions {
	folders: ObjectReferenceFilterOption[];
	labels: ObjectReferenceFilterOption[];
}

let cached: Promise<ObjectReferenceFilterOptions> | null = null;

async function loadList(url: string): Promise<Record<string, unknown>[]> {
	const res = await fetch(url);
	if (!res.ok) return [];
	const data = await res.json();
	const rows = data?.results ?? data;
	return Array.isArray(rows) ? rows : [];
}

/** Folders and filtering labels offered by object-reference question filters.
 *  Cached across question editors: a form can have many reference questions. */
export function loadObjectReferenceFilterOptions(): Promise<ObjectReferenceFilterOptions> {
	if (!cached) {
		cached = Promise.all([
			loadList('/folders?ordering=name'),
			loadList('/filtering-labels?ordering=label')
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
	}
	return cached;
}
