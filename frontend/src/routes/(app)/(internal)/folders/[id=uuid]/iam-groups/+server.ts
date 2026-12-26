import { BASE_API_URL } from '#lib/utils/constants.js';
import type { RequestHandler } from './$types';
import { errorFromBody } from '#lib/utils/errors.js';

// The roles that can be given on a domain, each with its group (GET), and the
// group that gives one of them, created on first use (POST).
const forward = async (fetch: typeof globalThis.fetch, id: string, init?: RequestInit) => {
	const res = await fetch(`${BASE_API_URL}/folders/${id}/iam-groups/`, init);
	if (!res.ok) {
		errorFromBody(res.status, await res.json().catch(() => ({})));
	}
	return new Response(res.body, {
		status: res.status,
		headers: { 'Content-Type': 'application/json' }
	});
};

export const GET: RequestHandler = async ({ fetch, params }) => forward(fetch, params.id);

export const POST: RequestHandler = async ({ fetch, params, request }) =>
	forward(fetch, params.id, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: await request.text()
	});
