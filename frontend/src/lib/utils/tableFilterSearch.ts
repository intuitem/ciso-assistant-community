import { listViewFields } from './table';
import { tableFilterStates } from './stores';

type FilterEntry = { value: string; param?: string };
type FilterState = Record<string, FilterEntry[]>;
/** Read-only view of query params, as `page.url.searchParams` exposes them. */
export type ReadableParams = Pick<URLSearchParams, 'get' | 'getAll'>;

/** Key under which ModelTable persists the filters of the table at `path`. */
export const tableFilterKey = (path: string, baseEndpoint = path) => `${path}::${baseEndpoint}`;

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
	params: ReadableParams,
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

/** Persist the `params` filters for the table at `path`; clears them when there are none. */
export function syncTableFilters(path: string, params: ReadableParams, baseEndpoint = path) {
	const key = tableFilterKey(path, baseEndpoint);
	const state = searchToFilterState(params);
	tableFilterStates.update((all) => {
		const next = { ...all };
		if (Object.keys(state).length) next[key] = state;
		else delete next[key];
		return next;
	});
}
