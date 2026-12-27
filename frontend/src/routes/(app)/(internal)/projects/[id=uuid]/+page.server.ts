import { getModelInfo } from '#lib/utils/crud.js';
import { loadDetail } from '#lib/utils/load.js';
import { BASE_API_URL } from '#lib/utils/constants.js';
import { fetchAllPages } from '#lib/utils/pagination.js';
import type { PageServerLoad } from './$types';
import { error, fail, redirect, type Actions } from '@sveltejs/kit';
import { nestedDeleteFormAction } from '#lib/utils/actions.js';

interface TerminologyTerm {
	id: string;
	name: string;
	translated_name?: string;
	hexcolor?: string;
	is_visible: boolean;
}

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
		fetchAllPages<TerminologyTerm>(
			event.fetch,
			`${BASE_API_URL}/terminologies/?field_path=project.status`
		).catch(() => []),
		fetchAllPages<TerminologyTerm>(
			event.fetch,
			`${BASE_API_URL}/terminologies/?field_path=project.health`
		).catch(() => [])
	]);

	const priorityOptions = priorityRes.ok ? await priorityRes.json() : [];
	const kindOptions = kindRes.ok ? await kindRes.json() : [];
	const currencyOptions = currenciesRes.ok ? await currenciesRes.json() : [];

	function toEnumOptions(items: TerminologyTerm[]): { value: string; label: string }[] {
		return items
			.filter((t) => t.is_visible)
			.map((t) => ({ value: t.id, label: t.translated_name ?? t.name }));
	}
	const statusOptions = toEnumOptions(statusTerms);
	const healthOptions = toEnumOptions(healthTerms);
	// Keyed by the user-typed name: a Map keeps names like `__proto__` serializable.
	const toColors = (items: TerminologyTerm[]): Map<string, string> =>
		new Map(items.map((t) => [t.name, t.hexcolor ?? '']));
	const statusColors = toColors(statusTerms);
	const healthColors = toColors(healthTerms);

	const [snapshotsRes, objectRes] = await Promise.all([
		event.fetch(
			`${BASE_API_URL}/metrology/builtin-metric-samples/for_object/?model=project&object_id=${event.params.id}`
		),
		event.fetch(`${BASE_API_URL}/pmbok/projects/${event.params.id}/object/`)
	]);
	const rawSnapshots = snapshotsRes.ok ? await snapshotsRes.json() : [];
	const snapshots = Array.isArray(rawSnapshots) ? [...rawSnapshots].reverse() : [];

	// The ids the project links to, from the raw object: the read data masks the
	// objects the user cannot see, and a section save must send those links back
	// untouched. Without them the page does not load.
	if (!objectRes.ok) {
		error(objectRes.status, objectRes.statusText || 'Failed to load the linked objects');
	}
	const rawObject = await objectRes.json();
	const linkedIds = Object.fromEntries(
		[
			'parent_project',
			'status',
			'health',
			'linked_collection',
			'responsibility_matrices',
			'filtering_labels',
			'owner',
			'sponsor',
			'main_asset'
		].map((field) => [field, rawObject[field]])
	);

	const mainAsset = detail.data?.main_asset?.id;
	const [formsRes, journeys, responses] = await Promise.all([
		event.fetch(`${BASE_API_URL}/pmbok/projects/${event.params.id}/security-forms/`),
		fetchAllPages(event.fetch, `${BASE_API_URL}/journeys/?project=${event.params.id}`).catch(
			() => []
		),
		mainAsset
			? fetchAllPages(
					event.fetch,
					`${BASE_API_URL}/quick-form-responses/?subject_object_id=${mainAsset}`
				).catch(() => [])
			: []
	]);
	const securityForms: { id: string; name: string }[] = formsRes.ok ? await formsRes.json() : [];
	const openQualification = responses.find(
		(r) => r.status !== 'closed' && securityForms.some((f) => f.id === r.quick_form?.id)
	);

	return {
		...detail,
		securityForms,
		openQualification,
		// Newest first: the current one.
		securityJourney: journeys[0],
		linkedIds,
		priorityOptions,
		kindOptions,
		currencyOptions,
		statusOptions,
		healthOptions,
		statusColors,
		healthColors,
		snapshots
	};
};

export const actions: Actions = {
	delete: async (event) => {
		return nestedDeleteFormAction({ event });
	},
	qualify: async ({ request, fetch, params }) => {
		const data = await request.formData();
		const res = await fetch(`${BASE_API_URL}/pmbok/projects/${params.id}/qualify/`, {
			method: 'PUT',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({
				quick_form: data.get('quick_form'),
				start_journey: data.has('start_journey')
			})
		});
		const body = await res.json().catch(() => ({}));
		if (!res.ok || !body.redirect) {
			return fail(res.ok ? 500 : res.status, { error: body.error ?? 'anErrorOccurred' });
		}
		redirect(303, body.redirect);
	}
};
