import { BASE_API_URL } from '#lib/utils/constants.js';
import type { RequestHandler } from './$types';
import { ensureEnterpriseEdition } from '#lib/utils/access-control.js';

export const GET: RequestHandler = async ({ fetch, params }) => {
	ensureEnterpriseEdition();
	const endpoint = `${BASE_API_URL}/custom-email-templates/default/${encodeURIComponent(params.template_key)}/${encodeURIComponent(params.language)}/`;
	const res = await fetch(endpoint);
	const responseData = await res.text();

	return new Response(responseData, {
		status: res.status,
		headers: {
			'Content-Type': res.headers.get('Content-Type') ?? 'application/json'
		}
	});
};
