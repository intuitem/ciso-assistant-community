import { BASE_API_URL } from '#lib/utils/constants.js';
import type { RequestHandler } from './$types';

// The range a metric's value usually falls in for the period holding a day:
// what the record strip compares a typed value with.
export const GET: RequestHandler = async ({ fetch, params, url }) => {
	const query = new URLSearchParams({ period: url.searchParams.get('period') ?? '' });
	const res = await fetch(
		`${BASE_API_URL}/metrology/metric-instances/${encodeURIComponent(params.id)}/usual-range/?${query}`
	);
	return new Response(await res.text(), {
		status: res.status,
		headers: { 'Content-Type': 'application/json' }
	});
};
