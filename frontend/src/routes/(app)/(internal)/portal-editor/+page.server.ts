import { m } from '#paraglide/messages.js';
import { BASE_API_URL } from '#lib/utils/constants.js';
import { fetchAllPages } from '#lib/utils/pagination.js';
import { del, postJSON } from '#lib/utils/portalApi.js';
import { error, fail, redirect, type Actions } from '@sveltejs/kit';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ fetch, locals }) => {
	if (!(await locals.getFeatureFlags())?.custom_portals) redirect(302, '/');
	const [portals, presets, pendingRes] = await Promise.all([
		fetchAllPages(fetch, `${BASE_API_URL}/portals/`),
		fetchAllPages(fetch, `${BASE_API_URL}/portal-presets/`),
		fetch(`${BASE_API_URL}/document-access-requests/?status=pending&limit=1`)
	]).catch((e) => {
		error(e?.status ?? 500, 'Failed to load portals');
	});
	// Null where nobody can request documents.
	const pendingRequests: number | null = pendingRes.ok ? (await pendingRes.json()).count : null;
	return { portals, presets, pendingRequests, title: m.managePortals() };
};

export const actions: Actions = {
	createPortal: async ({ request, fetch }) => {
		const data = await request.formData();
		const name = data.get('name') as string;
		if (!name?.trim()) return fail(400, { error: 'Name required' });
		const res = await postJSON(fetch, '/portals/', {
			name: name.trim(),
			is_public: data.get('visibility') === 'public'
		});
		if (!res.ok) return fail(res.status, { error: await res.text() });
		redirect(303, `/portal-editor/${(await res.json()).id}`);
	},
	usePreset: async ({ request, fetch }) => {
		const preset = (await request.formData()).get('preset');
		const res = await postJSON(fetch, '/portals/from-preset/', { preset });
		if (!res.ok) return fail(res.status, { error: await res.text() });
		redirect(303, `/portal-editor/${(await res.json()).id}`);
	},
	deletePortal: async ({ request, fetch }) => {
		const id = (await request.formData()).get('id');
		const res = await del(fetch, `/portals/${id}/`);
		if (!res.ok) return fail(res.status, { error: await res.text() });
		return { success: true };
	},
	deletePreset: async ({ request, fetch }) => {
		const id = (await request.formData()).get('id');
		const res = await del(fetch, `/portal-presets/${id}/`);
		if (!res.ok) return fail(res.status, { error: await res.text() });
		return { success: true };
	}
};
