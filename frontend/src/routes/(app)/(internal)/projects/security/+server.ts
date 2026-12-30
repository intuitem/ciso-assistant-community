import { BASE_API_URL } from '#lib/utils/constants.js';
import { errorFromBody } from '#lib/utils/errors.js';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async ({ fetch, url }) => {
	const res = await fetch(`${BASE_API_URL}/pmbok/projects/security-situations/${url.search}`);
	const data = await res.json();
	if (!res.ok) errorFromBody(res.status, data);
	return Response.json(data);
};
