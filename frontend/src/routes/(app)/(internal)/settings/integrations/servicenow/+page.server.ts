import { z } from 'zod';
import { fail } from '@sveltejs/kit';
import { superValidate } from 'sveltekit-superforms/server';
import { setFlash } from 'sveltekit-flash-message/server';
import type { Actions, PageServerLoad } from './$types';
import { zod4 as zod } from 'sveltekit-superforms/adapters';
import { BASE_API_URL } from '#lib/utils/constants.js';
import { m } from '#paraglide/messages.js';
import { ensureEnterpriseEdition } from '#lib/utils/access-control.js';

const schema = z.object({
	id: z.string(),
	provider_id: z.string(),
	folder_id: z.string(),
	is_active: z.boolean().default(true),
	webhook_secret: z.string().optional(),
	credentials: z.object({
		instance_url: z.string().url(),
		username: z.string(),
		password: z.string().optional()
	}),
	settings: z.object({
		enable_outgoing_sync: z.boolean().default(false),
		enable_incoming_sync: z.boolean().default(false),
		table_name: z.string(),
		field_map: z.record(z.string(), z.any()).default({}).optional(),
		value_map: z.record(z.string(), z.any()).default({}).optional(),
		models: z.record(z.string(), z.any()).default({}).optional()
	})
});

export const load: PageServerLoad = async ({ fetch, locals }) => {
	const response = await fetch(`${BASE_API_URL}/integrations/configs/?provider__name=servicenow`);
	let config = {};
	if (response.ok) {
		config = await response.json().then((res) => res.results[0]);
	}
	if (!config) {
		const providerResponse = await fetch(`${BASE_API_URL}/integrations/providers/?name=servicenow`);
		if (!providerResponse.ok) {
			throw new Error('Failed to fetch ServiceNow provider information');
		}
		const providerData = await providerResponse.json();
		const provider = providerData.results[0];
		config = {
			folder_id: (await locals.getUser())?.root_folder_id,
			provider_id: provider.id
		};
	}
	// Seed the nested per-model structure so the asset FieldMapper's form paths
	// (settings.models.asset.*) exist for binding.
	config.settings = config.settings ?? {};
	config.settings.models = config.settings.models ?? {};
	config.settings.models.asset = config.settings.models.asset ?? {
		field_map: {},
		value_map: {}
	};

	const form = await superValidate(config, zod(schema), { errors: false });
	return {
		form,
		config,
		provider: 'servicenow',
		schema: JSON.stringify(schema),
		title: m.serviceNowIntegrationConfig()
	};
};

export const actions: Actions = {
	save: async (event) => {
		ensureEnterpriseEdition();
		const form = await superValidate(event.request, zod(schema));
		if (!form.valid) {
			return { form };
		}

		const { id, ...data } = form.data;

		const body = {
			...data
		};

		const response = id
			? await event.fetch(`${BASE_API_URL}/integrations/configs/${id}/`, {
					method: 'PATCH',
					body: JSON.stringify(body)
				})
			: await event.fetch(`${BASE_API_URL}/integrations/configs/`, {
					method: 'POST',
					body: JSON.stringify(body)
				});

		if (!response.ok) {
			const rawBody = await response.text();
			let detail = '';
			try {
				const parsed = JSON.parse(rawBody);
				detail =
					typeof parsed === 'string'
						? parsed
						: parsed.detail || parsed.error || JSON.stringify(parsed);
			} catch {
				detail = rawBody.slice(0, 200);
			}
			console.error('Failed to save ServiceNow integration config:', detail);
			setFlash(
				{
					type: 'error',
					message: `Failed to save ServiceNow integration config: ${detail}`
				},
				event
			);
			return fail(400, { form: form });
		}
		setFlash(
			{ type: 'success', message: 'Successfully saved ServiceNow integration config' },
			event
		);
		return { form };
	}
};
