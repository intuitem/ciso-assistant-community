import { BASE_API_URL } from '#lib/utils/constants.js';

import { error } from '@sveltejs/kit';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async ({ fetch, params, url }) => {
	// Off unless ticked: assignments name users by email address.
	const query =
		url.searchParams.get('include_assignments') === 'true' ? '?include_assignments=true' : '';
	const endpoint = `${BASE_API_URL}/folders/${params.id}/export/${query}`;

	const res = await fetch(endpoint);
	if (!res.ok) {
		error(res.status, 'Error fetching the dump file');
	}

	const fileName = `ciso-assistant-domain-export-${new Date().toISOString()}.bak`;

	return new Response(await res.blob(), {
		headers: {
			'Content-Type': 'application/zip',
			'Content-Disposition': `attachment; filename="${fileName}"`,
			'X-Hidden-Objects': res.headers.get('X-Hidden-Objects') ?? '0'
		}
	});
};
