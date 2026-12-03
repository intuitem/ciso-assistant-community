import { BASE_API_URL } from '#lib/utils/constants.js';
import type { RequestHandler } from './$types';

// What syncing the linked MSS service would change; nothing is written.
export const GET: RequestHandler = async ({ fetch, params }) => {
	const res = await fetch(`${BASE_API_URL}/integrations/mss/assets/${params.id}/preview/`);
	return Response.json(await res.json().catch(() => ({})), { status: res.status });
};
