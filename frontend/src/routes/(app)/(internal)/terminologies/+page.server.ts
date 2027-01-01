import { BASE_API_URL } from '#lib/utils/constants.js';
import { fetchAllPages } from '#lib/utils/pagination.js';
import type { TerminologyValue } from '#lib/utils/terminology-filters.js';
import { m } from '#paraglide/messages.js';
import { error } from '@sveltejs/kit';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ fetch }) => {
	const [res, values] = await Promise.all([
		fetch(`${BASE_API_URL}/terminologies/summary/`),
		fetchAllPages<TerminologyValue>(fetch, `${BASE_API_URL}/terminologies/?ordering=order,name`)
	]).catch((e) => error(e.status ?? 500, 'Error loading terminologies'));
	if (!res.ok) error(res.status, 'Error loading terminologies');
	return { fields: await res.json(), values, title: m.terminologies() };
};
