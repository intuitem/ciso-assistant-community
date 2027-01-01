import { BASE_API_URL } from '#lib/utils/constants.js';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async ({ params, fetch }) => {
	const res = await fetch(`${BASE_API_URL}/journey-steps/${params.stepId}/request-approval/`);
	return Response.json(await res.json().catch(() => ({})), { status: res.status });
};

export const PUT: RequestHandler = async ({ params, request, fetch }) => {
	const res = await fetch(`${BASE_API_URL}/journey-steps/${params.stepId}/request-approval/`, {
		method: 'PUT',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify(await request.json())
	});
	return Response.json(await res.json().catch(() => ({})), { status: res.status });
};
