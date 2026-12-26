import { BASE_API_URL } from '#lib/utils/constants.js';
import type { RequestHandler } from './$types';
import { errorFromBody } from '#lib/utils/errors.js';

// One level of the domain tree, a page at a time: see FolderViewSet.tree_children.
export const GET: RequestHandler = async ({ fetch, url }) => {
	const params = url.searchParams.toString();
	const res = await fetch(`${BASE_API_URL}/folders/tree-children/${params ? '?' + params : ''}`);
	if (!res.ok) {
		errorFromBody(res.status, await res.json().catch(() => ({})));
	}
	return new Response(res.body, {
		status: res.status,
		headers: { 'Content-Type': 'application/json' }
	});
};
