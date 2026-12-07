import { BASE_API_URL } from '#lib/utils/constants.js';
import type { PageServerLoad } from './$types';
import { ensureEnterpriseEdition } from '#lib/utils/access-control.js';

export const load = (async ({ fetch, params }) => {
	ensureEnterpriseEdition();
	const URLModel = 'requirement-nodes';
	const endpoint = `${BASE_API_URL}/${URLModel}/${params.id}/inspect_requirement/`;
	const response = await fetch(endpoint).then((res) => res.json());
	return {
		requirementAssessments: response.requirement_assessments,
		metrics: response.metrics
	};
}) satisfies PageServerLoad;
