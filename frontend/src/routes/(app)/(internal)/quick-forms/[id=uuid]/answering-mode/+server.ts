import { BASE_API_URL } from '#lib/utils/constants.js';
import type { RequestHandler } from './$types';

export const POST: RequestHandler = async ({ fetch, params, request }) => {
	const { answering_mode } = await request.json();
	const res = await fetch(`${BASE_API_URL}/quick-forms/${params.id}/answering-mode/`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ answering_mode })
	});
	return Response.json(await res.json().catch(() => ({})), { status: res.status });
};
