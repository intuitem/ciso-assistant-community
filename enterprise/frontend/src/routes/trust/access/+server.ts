import { postJSON } from '#lib/utils/portalApi.js';
import { error } from '@sveltejs/kit';
import type { RequestHandler } from './$types';

// A visitor asks for documents, from /trust (no portal token) or /trust/<token>.
export const POST: RequestHandler = async ({ request, fetch }) => {
	const body = await request.json().catch(() => error(400, 'Invalid request'));
	const { portal, ...submission } = body ?? {};
	const target = portal ? encodeURIComponent(String(portal)) : 'primary';
	const res = await postJSON(fetch, `/public/portals/${target}/access-requests/`, submission);
	return new Response(null, { status: res.status });
};
