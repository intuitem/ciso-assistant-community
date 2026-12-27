import { BASE_API_URL } from '#lib/utils/constants.js';
import { error, json } from '@sveltejs/kit';
import type { RequestHandler } from './$types';

const ENDPOINT = `${BASE_API_URL}/folders/clean-unused-iam-groups/`;

// GET previews the cleanup, POST runs it: both answer the groups removed and
// the domains that lose theirs.
const forward = async (fetch: typeof globalThis.fetch, method: 'GET' | 'POST') => {
	const response = await fetch(ENDPOINT, { method });
	if (!response.ok) {
		throw error(response.status, await response.text());
	}
	return json(await response.json());
};

export const GET: RequestHandler = async ({ fetch }) => forward(fetch, 'GET');
export const POST: RequestHandler = async ({ fetch }) => forward(fetch, 'POST');
