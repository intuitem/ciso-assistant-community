import { BASE_API_URL } from '#lib/utils/constants.js';
import { errorFromBody } from '#lib/utils/errors.js';
import { m } from '#paraglide/messages.js';

import type { PageServerLoad } from './$types';

export const load = (async ({ fetch, params }) => {
	const URLModel = 'business-impact-analysis';
	const endpoint = `${BASE_API_URL}/resilience/${URLModel}/${params.id}/`;

	const res = await fetch(endpoint);
	if (!res.ok) errorFromBody(res.status, await res.json());
	const business_impact_analysis = await res.json();
	return { URLModel, business_impact_analysis, title: m.actionPlan() };
}) satisfies PageServerLoad;
