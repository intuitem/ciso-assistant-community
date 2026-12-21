import { BASE_API_URL } from '#lib/utils/constants.js';
import { error } from '@sveltejs/kit';
import type { RequestHandler } from './$types';

// Reviewer/folder surface only: /my-requests/ has no report action, so the export
// link is hidden for requester-only viewers and there is no fallback.
export const GET: RequestHandler = async ({ fetch, params, locals }) => {
	// +server.ts handlers do not run the parent layout's load, so this route carries its
	// own session check rather than inheriting one.
	if (!(await locals.getUser())) error(401, 'Unauthorized');

	const res = await fetch(`${BASE_API_URL}/quick-form-responses/${params.id}/report/`);
	if (res.ok) {
		const headers = new Headers();
		for (const h of [
			'content-type',
			'content-disposition',
			'content-length',
			'x-content-type-options',
			'content-security-policy',
			'referrer-policy'
		]) {
			const value = res.headers.get(h);
			if (value) headers.set(h, value);
		}
		return new Response(res.body, { headers });
	}
	error(res.status === 403 || res.status === 404 ? 404 : res.status, 'Report not found');
};
