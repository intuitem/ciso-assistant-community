import { BASE_API_URL } from '#lib/utils/constants.js';
import { error } from '@sveltejs/kit';
import type { RequestHandler } from './$types';

// Reviewer surface first, requester's own as fallback: a requester holds no folder
// rights on their own request. Same pattern as the attachment download route.
export const GET: RequestHandler = async ({ fetch, params, locals }) => {
	// +server.ts handlers do not run the parent layout's load, so this route carries its
	// own session check rather than inheriting one.
	if (!(await locals.getUser())) error(401, 'Unauthorized');

	const paths = [
		`${BASE_API_URL}/quick-form-responses/${params.id}/report/`,
		`${BASE_API_URL}/my-requests/${params.id}/report/`
	];
	for (const path of paths) {
		const res = await fetch(path);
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
		if (res.status !== 403 && res.status !== 404) error(res.status, 'Report unavailable');
	}
	error(404, 'Report not found');
};
