import { BASE_API_URL } from '#lib/utils/constants.js';
import { error, redirect } from '@sveltejs/kit';

import type { PageServerLoad } from './$types';

export const load = (async ({ fetch, url }) => {
	// Only the matrix's own filter goes through: the table below writes its
	// cell filters (impact, effort) to the page URL too.
	const params = new URLSearchParams();
	for (const status of url.searchParams.getAll('exclude_status')) {
		params.append('exclude_status', status);
	}
	const query = params.size ? `?${params}` : '';
	const endpoint = `${BASE_API_URL}/applied-controls/impact_effort/${query}`;

	const res = await fetch(endpoint);
	if (!res.ok) {
		// A status the backend does not know is refused. Drop the filter so the
		// matrix and the table below it still load.
		if (res.status === 400 && params.size) {
			const unfiltered = new URL(url);
			unfiltered.searchParams.delete('exclude_status');
			redirect(307, `${unfiltered.pathname}${unfiltered.search}`);
		}
		error(res.status, 'Could not load the impact/effort matrix');
	}
	const data = await res.json();

	return { data };
}) satisfies PageServerLoad;
