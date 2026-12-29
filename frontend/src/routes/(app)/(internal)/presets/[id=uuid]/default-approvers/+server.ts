import { BASE_API_URL } from '#lib/utils/constants.js';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async ({ params, fetch }) => {
	const res = await fetch(`${BASE_API_URL}/presets/${params.id}/default-approvers/`);
	return Response.json(await res.json().catch(() => ({})), { status: res.status });
};

export const PUT: RequestHandler = async ({ params, request, fetch }) => {
	const res = await fetch(`${BASE_API_URL}/presets/${params.id}/default-approvers/`, {
		method: 'PUT',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify(await request.json())
	});
	return Response.json(await res.json().catch(() => ({})), { status: res.status });
};
