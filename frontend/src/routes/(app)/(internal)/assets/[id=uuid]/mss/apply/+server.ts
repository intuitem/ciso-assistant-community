import { BASE_API_URL } from '#lib/utils/constants.js';
import type { RequestHandler } from './$types';

// Write the previewed rows the reviewer kept.
export const POST: RequestHandler = async ({ fetch, params, request }) => {
	const { keys } = await request.json();
	const res = await fetch(`${BASE_API_URL}/integrations/mss/assets/${params.id}/apply/`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ keys })
	});
	return Response.json(await res.json().catch(() => ({})), { status: res.status });
};
