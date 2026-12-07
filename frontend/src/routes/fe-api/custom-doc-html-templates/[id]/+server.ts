import { BASE_API_URL } from '#lib/utils/constants.js';
import type { RequestHandler } from './$types';
import { ensureEnterpriseEdition } from '#lib/utils/access-control.js';

export const PATCH: RequestHandler = async ({ fetch, request, params }) => {
	ensureEnterpriseEdition();
	const body = await request.text();
	const endpoint = `${BASE_API_URL}/custom-doc-html-templates/${encodeURIComponent(params.id)}/`;
	const res = await fetch(endpoint, {
		method: 'PATCH',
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

export const DELETE: RequestHandler = async ({ fetch, params }) => {
	ensureEnterpriseEdition();
	const endpoint = `${BASE_API_URL}/custom-doc-html-templates/${encodeURIComponent(params.id)}/`;
	const res = await fetch(endpoint, {
		method: 'DELETE'
	});

	if (res.status === 204) {
		return new Response(null, { status: 204 });
	}

	const responseData = await res.text();
	return new Response(responseData, {
		status: res.status,
		headers: {
			'Content-Type': res.headers.get('Content-Type') ?? 'application/json'
		}
	});
};

export const POST: RequestHandler = async ({ fetch, request, params }) => {
	ensureEnterpriseEdition();
	const contentType = request.headers.get('Content-Type') ?? '';

	// File upload proxy
	const endpoint = `${BASE_API_URL}/custom-doc-html-templates/${encodeURIComponent(params.id)}/upload/`;
	const body = await request.arrayBuffer();
	const res = await fetch(endpoint, {
		method: 'POST',
		body,
		headers: {
			'Content-Type': contentType,
			'Content-Disposition': request.headers.get('Content-Disposition') ?? ''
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
