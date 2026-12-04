import { BASE_API_URL } from '#lib/utils/constants.js';
import type { RequestHandler } from './$types';
import { ensureEnterpriseEdition } from '#lib/utils/access-control.js';

export const GET: RequestHandler = async ({ fetch, params }) => {
	ensureEnterpriseEdition();
	const endpoint = `${BASE_API_URL}/custom-word-templates/download-default/${encodeURIComponent(params.template_key)}/${encodeURIComponent(params.language)}/`;
	const res = await fetch(endpoint);

	return new Response(res.body, {
		status: res.status,
		headers: {
			'Content-Type':
				res.headers.get('Content-Type') ??
				'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
			'Content-Disposition': res.headers.get('Content-Disposition') ?? ''
		}
	});
};
