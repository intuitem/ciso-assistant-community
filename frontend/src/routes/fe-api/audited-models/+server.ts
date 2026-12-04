import { BASE_API_URL } from '#lib/utils/constants.js';
import { error } from '@sveltejs/kit';
import type { RequestHandler } from './$types';
import { ensureEnterpriseEdition } from '#lib/utils/access-control.js';

export const GET: RequestHandler = async ({ fetch }) => {
	ensureEnterpriseEdition();
	const response = await fetch(`${BASE_API_URL}/audited-models/`);

	if (!response.ok) {
		throw error(response.status, await response.text());
	}

	return Response.json(await response.json());
};
