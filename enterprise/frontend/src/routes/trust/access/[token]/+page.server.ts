import { BASE_API_URL } from '#lib/utils/constants.js';
import { error } from '@sveltejs/kit';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ params, fetch, setHeaders }) => {
	const res = await fetch(`${BASE_API_URL}/public/access/${encodeURIComponent(params.token)}/`);
	if (!res.ok && res.status !== 404) error(502, 'Unavailable');
	// The address is the credential: keep it out of caches and of the sites linked from here.
	setHeaders({ 'cache-control': 'no-store', 'referrer-policy': 'no-referrer' });
	return { access: res.ok ? await res.json() : null, token: params.token };
};
