import { BASE_API_URL } from '#lib/utils/constants.js';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ fetch, locals }) => {
	const res = await fetch(`${BASE_API_URL}/public/portals/primary/`);
	const portal = res.ok ? await res.json() : null;
	locals.indexable = portal?.branding?.indexable === true;
	return { portal };
};
