import { BASE_API_URL } from '#lib/utils/constants.js';
import type { RequestHandler } from './$types';
import { ensureEnterpriseEdition } from '#lib/utils/access-control.js';

export const GET: RequestHandler = async ({ fetch, url }) => {
	ensureEnterpriseEdition();
	const endpoint = `${BASE_API_URL}/custom-doc-html-templates/${url.search}`;
	const res = await fetch(endpoint);
	const responseData = await res.text();

	return new Response(responseData, {
		status: res.status,
		headers: {
			'Content-Type': res.headers.get('Content-Type') ?? 'application/json'
		}
	});
};

export const POST: RequestHandler = async ({ fetch, request }) => {
	ensureEnterpriseEdition();
	const body = await request.text();
	const endpoint = `${BASE_API_URL}/custom-doc-html-templates/`;
	const res = await fetch(endpoint, {
		method: 'POST',
		body,
		headers: {
			'Content-Type': 'application/json'
		}
	});
	const responseData = await res.text();

	return new Response(responseData, {
		status: res.status,
		headers: {
			'Content-Type': res.headers.get('Content-Type') ?? 'application/json'
		}
	});
};
