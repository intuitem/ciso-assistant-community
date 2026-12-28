import { getModelInfo } from '#lib/utils/crud.js';
import { loadDetail } from '#lib/utils/load.js';
import { BASE_API_URL } from '#lib/utils/constants.js';
import { discardBody } from '#lib/utils/responses.js';
import type { PageServerLoad } from './$types';
import { type Actions } from '@sveltejs/kit';
import { nestedDeleteFormAction } from '#lib/utils/actions.js';

const PERIOD_COUNTS = [6, 12];

export const load: PageServerLoad = async (event) => {
	const detail = await loadDetail({
		event,
		model: getModelInfo('metric-definitions'),
		id: event.params.id
	});

	const asked = Number(event.url.searchParams.get('periods'));
	const periods = PERIOD_COUNTS.includes(asked) ? asked : PERIOD_COUNTS[0];
	const params = new URLSearchParams({ periods: String(periods) });
	const frequency = event.url.searchParams.get('frequency');
	if (frequency) params.set('frequency', frequency);
	// Who recorded what, period by period: read for the Tracking tab only.
	// The page still opens when it cannot be read.
	const collection =
		event.url.searchParams.get('tab') === 'tracking'
			? await event
					.fetch(
						`${BASE_API_URL}/metrology/metric-definitions/${event.params.id}/collection/?${params}`
					)
					.then((res) => (res.ok ? res.json() : discardBody(res).then(() => null)))
					.catch(() => null)
			: null;

	return { ...detail, collection, collectionPeriods: periods };
};

export const actions: Actions = {
	delete: async (event) => {
		return nestedDeleteFormAction({ event });
	}
};
