import { type NumericRange } from '@sveltejs/kit';
import type { RequestHandler } from './$types';
import { BASE_API_URL } from '#lib/utils/constants.js';
import { errorFromBody } from '#lib/utils/errors.js';
import { ensureEnterpriseEdition } from '#lib/utils/access-control.js';

export const GET: RequestHandler = async ({ fetch, params, url }) => {
	ensureEnterpriseEdition();
	const endpoint = `${BASE_API_URL}/integrations/configs/${params.id}/remote-objects/autocomplete/?${url.searchParams.toString()}`;
	const res = await fetch(endpoint);
	if (!res.ok) {
		errorFromBody(res.status as NumericRange<400, 599>, await res.json());
	}
	const data = await res.json();

	return new Response(JSON.stringify(data), {
		status: res.status,
		headers: {
			'Content-Type': 'application/json'
		}
	});
};
