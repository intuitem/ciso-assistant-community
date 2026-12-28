import { defaultDeleteFormAction } from '#lib/utils/actions.js';
import { BASE_API_URL } from '#lib/utils/constants.js';
import { safeTranslate } from '#lib/utils/i18n.js';
import { fetchAllPages } from '#lib/utils/pagination.js';
import { TERMINOLOGY_FIELDS, type TerminologyField } from '#lib/utils/terminology-fields.js';
import { error, fail } from '@sveltejs/kit';
import { superValidate } from 'sveltekit-superforms';
import { zod4 as zod } from 'sveltekit-superforms/adapters';
import { z } from 'zod';
import type { Actions, PageServerLoad } from './$types';

const ENDPOINT = `${BASE_API_URL}/terminologies/`;

export const load: PageServerLoad = async ({ fetch, params }) => {
	const fieldPath = params.field_path as TerminologyField;
	const terminologies = await fetchAllPages(
		fetch,
		`${ENDPOINT}?field_path=${encodeURIComponent(fieldPath)}&ordering=order,name`
	).catch((e) => error(e.status ?? 500, 'Error loading terminologies'));
	return {
		fieldPath,
		terminologies,
		deleteForm: await superValidate(zod(z.object({ id: z.string().uuid() }))),
		title: safeTranslate(TERMINOLOGY_FIELDS[fieldPath])
	};
};

async function forward(fetch: typeof globalThis.fetch, url: string, init: RequestInit) {
	const res = await fetch(url, {
		...init,
		headers: { 'Content-Type': 'application/json' }
	});
	if (!res.ok) {
		const body = await res.json().catch(() => ({}));
		return fail(res.status, { error: body });
	}
	return { ok: true };
}

export const actions: Actions = {
	create: async ({ request, fetch, params }) => {
		const form = await request.formData();
		return forward(fetch, ENDPOINT, {
			method: 'POST',
			body: JSON.stringify({
				name: form.get('name'),
				hexcolor: form.get('hexcolor') ?? '',
				field_path: params.field_path
			})
		});
	},
	update: async ({ request, fetch }) => {
		const form = await request.formData();
		const id = z.string().uuid().safeParse(form.get('id'));
		let payload: unknown;
		try {
			payload = JSON.parse(String(form.get('payload') ?? '{}'));
		} catch {
			return fail(400, { error: 'Invalid payload' });
		}
		if (!id.success) return fail(400, { error: 'Invalid id' });
		return forward(fetch, `${ENDPOINT}${id.data}/`, {
			method: 'PATCH',
			body: JSON.stringify(payload)
		});
	},
	delete: (event) => defaultDeleteFormAction({ event, urlModel: 'terminologies' }),
	reorder: async ({ request, fetch, params }) => {
		const form = await request.formData();
		let ids: unknown;
		try {
			ids = JSON.parse(String(form.get('ids') ?? '[]'));
		} catch {
			return fail(400, { error: 'Invalid ids' });
		}
		return forward(fetch, `${ENDPOINT}reorder/`, {
			method: 'POST',
			body: JSON.stringify({ field_path: params.field_path, ids })
		});
	}
};
