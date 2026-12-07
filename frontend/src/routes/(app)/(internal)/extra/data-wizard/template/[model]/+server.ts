import { BASE_API_URL } from '#lib/utils/constants.js';
import { contentDispositionHeader } from '#lib/utils/contentDisposition.js';
import { error } from '@sveltejs/kit';
import type { RequestHandler } from './$types';
import { ensureEnterpriseEdition } from '#lib/utils/access-control.js';

export const GET: RequestHandler = async ({ fetch, setHeaders, params }) => {
	ensureEnterpriseEdition();
	const endpoint = `${BASE_API_URL}/data-wizard/templates/${encodeURIComponent(params.model)}/`;

	const templateResponse = await fetch(endpoint);

	if (!templateResponse.ok || !templateResponse.body) {
		return error(templateResponse.status === 404 ? 404 : 500, 'Failed to fetch import template');
	}

	const contentType = templateResponse.headers.get('Content-Type') || 'application/octet-stream';
	const contentDisposition = templateResponse.headers.get('Content-Disposition');
	const fileName = contentDisposition?.split('filename=')[1]?.replace(/"/g, '').trim();

	if (!fileName) {
		return error(500, 'Invalid template response');
	}

	setHeaders({
		'Content-Type': contentType,
		'Content-Disposition': contentDispositionHeader(fileName)
	});

	return new Response(templateResponse.body);
};
