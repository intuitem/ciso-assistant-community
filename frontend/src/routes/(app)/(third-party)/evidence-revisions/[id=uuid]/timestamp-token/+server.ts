import { BASE_API_URL } from '#lib/utils/constants.js';
import {
	contentDispositionHeader,
	parseContentDispositionFilename
} from '#lib/utils/contentDisposition.js';
import { error } from '@sveltejs/kit';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async ({ fetch, params }) => {
	const res = await fetch(`${BASE_API_URL}/evidence-revisions/${params.id}/timestamp_token/`);
	if (!res.ok) {
		return error(res.status, 'Failed to fetch timestamp token');
	}
	const fileName =
		parseContentDispositionFilename(res.headers.get('Content-Disposition') ?? '') ??
		'timestamp.tsr';
	return new Response(await res.arrayBuffer(), {
		headers: {
			'Content-Type': 'application/timestamp-reply',
			'Content-Disposition': contentDispositionHeader(fileName)
		}
	});
};
