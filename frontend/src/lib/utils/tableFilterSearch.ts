import { listViewFields } from './table';
import { tableFilterStates } from './stores';

type FilterEntry = { value: string; param?: string };
type FilterState = Record<string, FilterEntry[]>;

/** Key under which ModelTable persists the filters of a table embedded at `path`. */
export const embeddedTableFilterKey = (path: string, baseEndpoint = path) =>
	`${path}::${baseEndpoint}`;

/** Query string (with leading `?`, or empty) carrying a persisted filter state. */
export function filterStateToSearch(state: FilterState | undefined): string {
	const params = new URLSearchParams();
	for (const [field, values] of Object.entries(state ?? {})) {
		for (const v of values ?? []) params.append(v.param ?? field, String(v.value));
	}
	const query = params.toString();
	return query ? `?${query}` : '';
}

/** Filter state of the `model` table filters found in `params`; other params are ignored. */
export function searchToFilterState(
	params: URLSearchParams,
	model = 'applied-controls'
): FilterState {
	const views = listViewFields as unknown as Record<
		string,
		{ filters?: Record<string, { params?: string[] } | undefined> }
	>;
	const filters = views[model]?.filters ?? {};
	const state: FilterState = {};
	for (const [field, config] of Object.entries(filters)) {
		const values = (config?.params ?? [field]).flatMap((param) =>
			params.getAll(param).map((value) => ({ value, param }))
		);
		if (values.length) state[field] = values;
	}
	return state;
}

/** Persist the `params` filters for the table embedded at `path`; clears it when there are none. */
export function syncEmbeddedTableFilters(path: string, params: URLSearchParams) {
	const key = embeddedTableFilterKey(path);
	const state = searchToFilterState(params);
	tableFilterStates.update((all) => {
		const next = { ...all };
		if (Object.keys(state).length) next[key] = state;
		else delete next[key];
		return next;
	});
}
