import { BASE_API_URL } from '#lib/utils/constants.js';
import { discardBody } from '#lib/utils/responses.js';
import { m } from '#paraglide/messages.js';
import { error } from '@sveltejs/kit';
import type { PageServerLoad } from './$types';

export const load = (async ({ fetch, url }) => {
	const res = await fetch(`${BASE_API_URL}/pmbok/projects/security-overview/`);
	if (!res.ok) {
		await discardBody(res);
		error(res.status === 403 ? 403 : 500);
	}
	// The table is keyed on the query: its filters are read once, at creation.
	return { title: m.projectSecurity(), overview: await res.json(), urlSearch: url.search };
}) satisfies PageServerLoad;
