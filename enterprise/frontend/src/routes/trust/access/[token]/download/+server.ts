import { BASE_API_URL } from '#lib/utils/constants.js';
import { proxyFile } from '#lib/utils/fileProxy.js';
import { redirect } from '@sveltejs/kit';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async ({ params, fetch }) => {
	const token = encodeURIComponent(params.token);
	const res = await fetch(`${BASE_API_URL}/public/access/${token}/file/`);
	// The page above explains that the link no longer works.
	if (res.status === 404) redirect(303, `/trust/access/${token}`);
	return proxyFile(res);
};
