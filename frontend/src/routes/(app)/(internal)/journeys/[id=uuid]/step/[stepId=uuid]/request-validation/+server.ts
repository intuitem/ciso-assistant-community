import { BASE_API_URL } from '#lib/utils/constants.js';
import type { RequestHandler } from './$types';

export const POST: RequestHandler = async ({ params, request, fetch }) => {
	const response = await fetch(
		`${BASE_API_URL}/journey-steps/${params.stepId}/request-validation/`,
		{
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify(await request.json().catch(() => ({})))
		}
	);
	const body = await response.json().catch(() => ({}));
	return Response.json(body, { status: response.status });
};
