import { BASE_API_URL } from '#lib/utils/constants.js';
import { error } from '@sveltejs/kit';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ params, fetch }) => {
	const res = await fetch(`${BASE_API_URL}/public/portals/${encodeURIComponent(params.token)}/`);
	if (!res.ok) error(404, 'Not found');
	return { portal: await res.json(), token: params.token };
};
