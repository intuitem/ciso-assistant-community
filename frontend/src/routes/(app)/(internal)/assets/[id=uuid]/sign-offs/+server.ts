import { BASE_API_URL } from '#lib/utils/constants.js';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async ({ fetch, params }) => {
	const res = await fetch(`${BASE_API_URL}/assets/${params.id}/sign-offs/`);
	return Response.json(await res.json().catch(() => []), { status: res.status });
};
