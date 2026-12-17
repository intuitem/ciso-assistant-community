import { error } from '@sveltejs/kit';

/** Stream a backend file response to the browser, or fail when the backend refused it. */
export const proxyFile = (res: Response): Response => {
	if (!res.ok) error(res.status === 404 ? 404 : 502, 'Not found');
	const headers = new Headers();
	for (const h of ['content-type', 'content-disposition', 'content-length']) {
		const v = res.headers.get(h);
		if (v) headers.set(h, v);
	}
	return new Response(res.body, { status: 200, headers });
};
