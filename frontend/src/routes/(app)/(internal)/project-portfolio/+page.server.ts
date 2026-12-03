import { BASE_API_URL } from '#lib/utils/constants.js';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ fetch }) => {
	const response = await fetch(`${BASE_API_URL}/journeys/portfolio/`);
	return { rows: response.ok ? await response.json() : [] };
};
