import { BASE_API_URL } from '#lib/utils/constants.js';
import { m } from '#paraglide/messages.js';

import { error } from '@sveltejs/kit';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async ({ fetch, params }) => {
	const endpoint = `${BASE_API_URL}/folders/${params.id}/export/`;

	const res = await fetch(endpoint);
	if (!res.ok) {
		const body = res.headers.get('content-type')?.includes('application/json')
			? await res.json()
			: null;
		if (body?.error === 'domainExportHasHiddenObjects') {
			// Refused rather than exported with holes: an incomplete dump would
			// not import faithfully.
			const count = Object.values(body.hidden ?? {}).reduce(
				(total: number, n) => total + Number(n),
				0
			);
			error(403, m.domainExportHasHiddenObjects({ count }));
		}
		error(400, 'Error fetching the dump file');
	}

	const fileName = `ciso-assistant-domain-export-${new Date().toISOString()}.bak`;

	return new Response(await res.blob(), {
		headers: {
			'Content-Type': 'application/zip',
			'Content-Disposition': `attachment; filename="${fileName}"`
		}
	});
};
