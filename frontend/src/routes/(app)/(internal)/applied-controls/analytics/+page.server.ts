import { BASE_API_URL } from '#lib/utils/constants.js';
import { getSecureRedirect } from '#lib/utils/helpers.js';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ fetch, url }) => {
	// Forward the user-applied filters from the table page so analytics reflect them.
	const queryParams = new URLSearchParams();
	for (const [key, value] of url.searchParams.entries()) {
		if (!['backUrl', 'backLabel', 'backTable'].includes(key)) {
			queryParams.append(key, value);
		}
	}
	const qs = queryParams.toString();
	const endpoint = `${BASE_API_URL}/applied-controls/analytics/${qs ? `?${qs}` : ''}`;

	const res = await fetch(endpoint);
	const analytics = res.ok ? await res.json() : null;

	const backUrl = getSecureRedirect(url.searchParams.get('backUrl')) || '/applied-controls';
	const backLabel = url.searchParams.get('backLabel') ?? 'Applied Controls';
	// The table to return to: its page path and its endpoint, which key its saved filters.
	const tablePath = backUrl.split('?')[0];
	const tableEndpoint = url.searchParams.get('backTable') ?? tablePath;

	return {
		analytics,
		hasFilters: qs.length > 0,
		filterSearch: qs ? `?${qs}` : '',
		backUrl,
		backLabel,
		tablePath,
		tableEndpoint
	};
};
