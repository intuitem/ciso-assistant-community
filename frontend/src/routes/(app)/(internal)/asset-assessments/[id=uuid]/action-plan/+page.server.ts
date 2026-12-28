import { BASE_API_URL } from '#lib/utils/constants.js';
import { errorFromBody } from '#lib/utils/errors.js';
import { m } from '#paraglide/messages.js';

import type { PageServerLoad } from './$types';

export const load = (async ({ fetch, params }) => {
	const URLModel = 'asset-assessments';
	const endpoint = `${BASE_API_URL}/resilience/${URLModel}/${params.id}/`;

	const res = await fetch(endpoint);
	if (!res.ok) errorFromBody(res.status, await res.json());
	const asset_assessment = await res.json();
	return { URLModel, asset_assessment, title: m.actionPlan() };
}) satisfies PageServerLoad;
