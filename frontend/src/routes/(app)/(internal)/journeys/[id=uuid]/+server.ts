import { BASE_API_URL } from '#lib/utils/constants.js';
import type { RequestHandler } from './$types';

export const DELETE: RequestHandler = async ({ params, fetch }) => {
	const response = await fetch(`${BASE_API_URL}/journeys/${params.id}/`, {
		method: 'DELETE'
	});

	if (!response.ok) {
		const error = await response.json().catch(() => ({ error: 'Failed to delete journey' }));
		return Response.json(error, { status: response.status });
	}

	return new Response(null, { status: 204 });
};

export const PATCH: RequestHandler = async ({ params, fetch, request }) => {
	const response = await fetch(`${BASE_API_URL}/journeys/${params.id}/`, {
		method: 'PATCH',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify(await request.json())
	});
	return new Response(response.body, { status: response.status, headers: response.headers });
};
