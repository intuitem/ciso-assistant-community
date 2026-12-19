import { BASE_API_URL } from '#lib/utils/constants.js';
import { proxyFile } from '#lib/utils/fileProxy.js';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async ({ params, url, fetch }) => {
	const format = url.searchParams.get('format') === 'xlsx' ? 'xlsx' : 'csv';
	return proxyFile(
		await fetch(
			`${BASE_API_URL}/public/snapshots/${encodeURIComponent(params.token)}/export/?format=${format}`
		)
	);
};
