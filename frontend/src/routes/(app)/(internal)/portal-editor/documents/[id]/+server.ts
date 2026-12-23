import { BASE_API_URL } from '#lib/utils/constants.js';
import { proxyFile } from '#lib/utils/fileProxy.js';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async ({ params, fetch }) =>
	proxyFile(await fetch(`${BASE_API_URL}/public-documents/${encodeURIComponent(params.id)}/file/`));
