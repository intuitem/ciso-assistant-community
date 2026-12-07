import { BASE_API_URL } from '#lib/utils/constants.js';
import { error } from '@sveltejs/kit';
import type { RequestHandler } from './$types';
import { ensureEnterpriseEdition } from '#lib/utils/access-control.js';

// Query parameters and response header of the paginated trail, passed through.
const FORWARDED_PARAMS = ['before', 'object_model'];
const NEXT_HEADER = 'X-Next-Before';

export const GET: RequestHandler = async ({ params, url, fetch }) => {
	ensureEnterpriseEdition();

	const { model, id } = params;

	const query = new URLSearchParams({ content_type: model, object_id: id });
	for (const name of FORWARDED_PARAMS) {
		const value = url.searchParams.get(name);
		if (value) query.set(name, value);
	}
	const response = await fetch(`${BASE_API_URL}/object-audit-trail/?${query}`);

	if (!response.ok) {
		throw error(response.status, await response.text());
	}

	const next = response.headers.get(NEXT_HEADER);
	return Response.json(await response.json(), {
		headers: next ? { [NEXT_HEADER]: next } : {}
	});
};
