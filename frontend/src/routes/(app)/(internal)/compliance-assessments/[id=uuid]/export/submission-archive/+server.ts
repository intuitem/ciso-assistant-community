import { BASE_API_URL } from '#lib/utils/constants.js';

import { error } from '@sveltejs/kit';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async ({ fetch, params }) => {
	const res = await fetch(
		`${BASE_API_URL}/compliance-assessments/${params.id}/submission-archive/`
	);
	if (!res.ok) {
		error(res.status, 'Error fetching the ZIP file');
	}

	return new Response(res.body, {
		headers: {
			'Content-Type': 'application/zip',
			'Content-Disposition': res.headers.get('Content-Disposition') ?? 'attachment',
			'Cache-Control': 'no-store'
		}
	});
};
