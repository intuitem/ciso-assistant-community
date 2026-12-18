import { error } from '@sveltejs/kit';

/** Stream a backend file response to the browser, or fail when the backend refused it. */
export const proxyFile = (res: Response): Response => {
	if (!res.ok) error([403, 404].includes(res.status) ? res.status : 502, 'Not found');
	// Access can be withdrawn at any time, so no cache may keep a copy.
	const headers = new Headers({
		'cache-control': 'no-store',
		'x-content-type-options': 'nosniff'
	});
	for (const h of ['content-type', 'content-disposition', 'content-length']) {
		const v = res.headers.get(h);
		if (v) headers.set(h, v);
	}
	return new Response(res.body, { status: 200, headers });
};
