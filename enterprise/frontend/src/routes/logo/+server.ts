import { BASE_API_URL } from '#lib/utils/constants.js';
import { error } from '@sveltejs/kit';
import type { RequestHandler } from './$types';

/** The logo of the instance as an image, for pages without a session such as the trust center. */
export const GET: RequestHandler = async ({ fetch }) => {
	const res = await fetch(`${BASE_API_URL}/client-settings/logo/`);
	if (!res.ok) error(404, 'Not found');
	const { data, mime_type } = await res.json();
	return new Response(Buffer.from(data, 'base64'), {
		headers: {
			'Cache-Control': 'private',
			'Content-Security-Policy': 'sandbox',
			'X-Content-Type-Options': 'nosniff',
			'Content-Type': mime_type
		}
	});
};
