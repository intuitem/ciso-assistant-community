import { defaultWriteFormAction } from '#lib/utils/actions.js';
import { BASE_API_URL } from '#lib/utils/constants.js';
import { getModelInfo, URL_MODEL_MAP } from '#lib/utils/crud.js';
import { modelSchema } from '#lib/utils/schemas.js';
import { m } from '#paraglide/messages.js';
import { type Actions, fail } from '@sveltejs/kit';
import { setFlash } from 'sveltekit-flash-message/server';
import { superValidate } from 'sveltekit-superforms';
import { zod4 as zod } from 'sveltekit-superforms/adapters';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ params, fetch }) => {
	const dashboardResponse = await fetch(`${BASE_API_URL}/journeys/${params.id}/dashboard/`);

	if (!dashboardResponse.ok) {
		return {
			journey: null,
			steps: [],
			stats: {},
			permissions: [],
			createForms: {},
			title: 'journeyDashboard'
		};
	}

	const dashboard = await dashboardResponse.json();

	const createForms: Record<string, any> = {};
	if (dashboard.journey.project) {
		for (const { target_model: urlModel } of dashboard.steps) {
			if (!URL_MODEL_MAP[urlModel] || createForms[urlModel]) continue;
			createForms[urlModel] = {
				form: await superValidate(
					{ folder: dashboard.journey.folder?.id },
					zod(modelSchema(urlModel)),
					{ errors: false }
				),
				model: getModelInfo(urlModel)
			};
		}
	}

	return {
		journey: dashboard.journey,
		steps: dashboard.steps,
		stats: dashboard.stats,
		permissions: dashboard.permissions as string[],
		createForms,
		title: 'journeyDashboard'
	};
};

export const actions: Actions = {
	createForStep: async (event) => {
		const model = event.url.searchParams.get('model') ?? '';
		const step = event.url.searchParams.get('step') ?? '';
		if (!URL_MODEL_MAP[model] || !step) return fail(400, { error: 'invalid step' });
		const result: any = await defaultWriteFormAction({
			event,
			urlModel: model,
			action: 'create',
			doRedirect: false
		});
		const id = result?.form?.message?.object?.id;
		if (id) {
			const linked = await event.fetch(
				`${BASE_API_URL}/journey-steps/${encodeURIComponent(step)}/deliverables/`,
				{
					method: 'PUT',
					headers: { 'Content-Type': 'application/json' },
					body: JSON.stringify({ model, id, linked: true })
				}
			);
			if (!linked.ok) setFlash({ type: 'error', message: m.stepLinkFailed() }, event);
		}
		return result;
	}
};
