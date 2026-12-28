import { BASE_API_URL } from '#lib/utils/constants.js';
import type { RequestHandler } from './$types';

// Overrides the asset's tier: adds a row to its tier history.
export const POST: RequestHandler = async ({ fetch, params, request }) => {
	const { tier, note } = await request.json();
	const res = await fetch(`${BASE_API_URL}/asset-tier-changes/`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ asset: params.id, tier, note })
	});
	return Response.json(await res.json().catch(() => ({})), { status: res.status });
};
