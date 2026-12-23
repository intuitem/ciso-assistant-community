import { BASE_API_URL } from '#lib/utils/constants.js';
import { error } from '@sveltejs/kit';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ params, url, fetch }) => {
	const portalToken = url.searchParams.get('portal');
	const [res, portalRes] = await Promise.all([
		fetch(`${BASE_API_URL}/public/snapshots/${encodeURIComponent(params.token)}/`),
		fetch(
			`${BASE_API_URL}/public/portals/${portalToken ? encodeURIComponent(portalToken) : 'primary'}/`
		)
	]);
	if (!res.ok) error(404, 'Not found');
	const portal = portalRes.ok ? await portalRes.json() : null;
	// Only borrow the name and branding of a portal that really shows this snapshot.
	const shown = portal?.sections?.some((s: any) =>
		s.items.some((i: any) => i.snapshot?.token === params.token)
	);
	return {
		snapshot: await res.json(),
		token: params.token,
		portal: shown ? { name: portal.name as string, branding: portal.branding } : null,
		portalHref: portalToken ? `/trust/${encodeURIComponent(portalToken)}` : '/trust'
	};
};
