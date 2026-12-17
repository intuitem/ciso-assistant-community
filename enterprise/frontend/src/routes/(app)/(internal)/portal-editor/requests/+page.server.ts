import { m } from '#paraglide/messages.js';
import { BASE_API_URL } from '#lib/utils/constants.js';
import { fetchAllPages } from '#lib/utils/pagination.js';
import { del, postJSON } from '#lib/utils/portalApi.js';
import { error, fail, redirect, type Actions } from '@sveltejs/kit';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ fetch, locals }) => {
	if (!(await locals.getFeatureFlags())?.custom_portals) redirect(302, '/');
	// shortcut: the whole list at once, paginate when an instance keeps thousands of requests.
	const requests = await fetchAllPages(fetch, `${BASE_API_URL}/document-access-requests/`).catch(
		(e) => {
			error(e?.status ?? 500, 'Failed to load access requests');
		}
	);
	return { requests, title: m.accessRequests() };
};

const answer =
	(verb: 'approve' | 'reject' | 'revoke'): Actions[string] =>
	async ({ request, fetch }) => {
		const id = encodeURIComponent(String((await request.formData()).get('id')));
		const res = await postJSON(fetch, `/document-access-requests/${id}/${verb}/`);
		if (!res.ok) return fail(res.status, { error: await res.text() });
		return { success: true };
	};

export const actions: Actions = {
	approve: answer('approve'),
	reject: answer('reject'),
	revoke: answer('revoke'),
	delete: async ({ request, fetch }) => {
		const id = encodeURIComponent(String((await request.formData()).get('id')));
		const res = await del(fetch, `/document-access-requests/${id}/`);
		if (!res.ok) return fail(res.status, { error: await res.text() });
		return { success: true };
	}
};
