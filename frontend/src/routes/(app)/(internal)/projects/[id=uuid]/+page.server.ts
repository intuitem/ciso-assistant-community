import { getModelInfo } from '#lib/utils/crud.js';
import { loadDetail } from '#lib/utils/load.js';
import { BASE_API_URL } from '#lib/utils/constants.js';
import { fetchAllPages } from '#lib/utils/pagination.js';
import type { PageServerLoad } from './$types';
import type { Actions } from '@sveltejs/kit';
import { nestedDeleteFormAction } from '#lib/utils/actions.js';

export const load: PageServerLoad = async (event) => {
	const detail = await loadDetail({
		event,
		model: getModelInfo('projects'),
		id: event.params.id
	});

	const [priorityRes, kindRes, currenciesRes, statusTerms, healthTerms] = await Promise.all([
		event.fetch(`${BASE_API_URL}/pmbok/projects/priority/`),
		event.fetch(`${BASE_API_URL}/pmbok/projects/kind/`),
		event.fetch(`${BASE_API_URL}/pmbok/projects/currencies/`),
		fetchAllPages(
			event.fetch,
			`${BASE_API_URL}/terminologies/?field_path=project.status&is_visible=true`
		).catch(() => []),
		fetchAllPages(
			event.fetch,
			`${BASE_API_URL}/terminologies/?field_path=project.health&is_visible=true`
		).catch(() => [])
	]);

	const priorityOptions = priorityRes.ok ? await priorityRes.json() : [];
	const kindOptions = kindRes.ok ? await kindRes.json() : [];
	const currencyOptions = currenciesRes.ok ? await currenciesRes.json() : [];

	function toEnumOptions(items: any[]): { value: string; label: string }[] {
		return items.map((t: any) => ({ value: t.id, label: t.translated_name ?? t.name }));
	}
	const statusOptions = toEnumOptions(statusTerms);
	const healthOptions = toEnumOptions(healthTerms);

	const snapshotsRes = await event.fetch(
		`${BASE_API_URL}/metrology/builtin-metric-samples/for_object/?model=project&object_id=${event.params.id}`
	);
	const rawSnapshots = snapshotsRes.ok ? await snapshotsRes.json() : [];
	const snapshots = Array.isArray(rawSnapshots) ? [...rawSnapshots].reverse() : [];

	// Journeys of this project (newest first = current) and unattached ones of its domain to pick from.
	const [journeys, domainJourneys] = await Promise.all([
		fetchAllPages(event.fetch, `${BASE_API_URL}/journeys/?project=${event.params.id}`).catch(
			() => []
		),
		detail.data?.folder?.id
			? fetchAllPages(
					event.fetch,
					`${BASE_API_URL}/journeys/?folder=${detail.data.folder.id}`
				).catch(() => [])
			: []
	]);

	return {
		...detail,
		journeys,
		attachableJourneys: domainJourneys.filter((j: any) => !j.project),
		priorityOptions,
		kindOptions,
		currencyOptions,
		statusOptions,
		healthOptions,
		snapshots
	};
};

export const actions: Actions = {
	delete: async (event) => {
		return nestedDeleteFormAction({ event });
	}
};
