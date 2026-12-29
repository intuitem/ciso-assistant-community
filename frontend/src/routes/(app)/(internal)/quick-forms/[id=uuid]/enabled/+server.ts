import { BASE_API_URL } from '#lib/utils/constants.js';
import type { RequestHandler } from './$types';

// Whether this form is offered in the assessment menus (the backend checks the right).
export const POST: RequestHandler = async ({ fetch, params, request }) => {
	const { enabled } = await request.json();
	const res = await fetch(`${BASE_API_URL}/quick-forms/${params.id}/enabled/`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ enabled })
	});
	return Response.json(await res.json().catch(() => ({})), { status: res.status });
};
