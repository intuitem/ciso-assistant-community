import { BASE_API_URL } from '#lib/utils/constants.js';
import { getModelInfo } from '#lib/utils/crud.js';
import { errorFromBody } from '#lib/utils/errors.js';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async ({ fetch, params, url }) => {
	const model = getModelInfo(params.model);
	const res = await fetch(
		`${BASE_API_URL}/${model.endpointUrl ?? params.model}/group_counts/${url.search}`
	);
	if (!res.ok) {
		errorFromBody(res.status, await res.json());
	}
	return new Response(res.body, {
		headers: { 'Content-Type': 'application/json' }
	});
};
