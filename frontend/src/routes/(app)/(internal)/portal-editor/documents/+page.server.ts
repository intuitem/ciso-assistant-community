import { m } from '#paraglide/messages.js';
import { BASE_API_URL } from '#lib/utils/constants.js';
import { fetchAllPages } from '#lib/utils/pagination.js';
import { del, patchJSON, postJSON } from '#lib/utils/portalApi.js';
import { error, fail, redirect, type Actions } from '@sveltejs/kit';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ fetch, locals }) => {
	const flags = await locals.getFeatureFlags();
	if (!flags?.custom_portals) redirect(302, '/');
	// FolderTreeSelect on the page fetches its own org tree, so we only need the documents.
	const [documents, catalog, mailRes] = await Promise.all([
		fetchAllPages(fetch, `${BASE_API_URL}/public-documents/`),
		// Only the source picker needs it: without it the page still works.
		flags.document_management
			? fetch(`${BASE_API_URL}/document-containers/catalog/`).then((res) =>
					res.ok ? res.json() : []
				)
			: [],
		fetch(`${BASE_API_URL}/document-access-requests/availability/`)
	]).catch((e) => {
		error(e?.status ?? 500, 'Failed to load documents');
	});
	// One entry per language. A linked document has no file to publish.
	const sources = catalog.flatMap((container: any) =>
		container.languages
			.filter((l: any) => l.source !== 'link')
			.map((l: any) => ({
				id: l.document_id,
				version: l.version_number,
				uploaded: l.source === 'uploaded',
				name: container.name,
				label: [container.ref_id, container.name, container.languages.length > 1 && l.locale]
					.filter(Boolean)
					.join(' - ')
			}))
	);
	return {
		title: m.publicDocuments(),
		documents,
		sources,
		// Null where nobody can request documents: they can only be public.
		canEmailLinks: mailRes.ok ? Boolean((await mailRes.json()).can_email_links) : null
	};
};

export const actions: Actions = {
	upload: async ({ request, fetch }) => {
		const data = await request.formData();
		const file = data.get('file');
		const name = (data.get('name') as string)?.trim();
		const folder = data.get('folder') as string;
		if (!file || !(file instanceof File) || file.size === 0)
			return fail(400, { error: 'File required' });
		if (!name) return fail(400, { error: 'Name required' });
		// Rebuild FormData — never forward the raw request stream (boundary loss).
		const body = new FormData();
		body.append('name', name);
		if (folder) body.append('folder', folder);
		body.append('file', file);
		const res = await fetch(`${BASE_API_URL}/public-documents/`, { method: 'POST', body });
		if (!res.ok) return fail(res.status, { error: await res.text() });
		return { success: true };
	},
	publish: async ({ request, fetch }) => {
		const data = await request.formData();
		const res = await postJSON(fetch, '/public-documents/from-document/', {
			document: data.get('document'),
			version: data.get('version'),
			name: data.get('name') ?? '',
			folder: data.get('folder')
		});
		if (!res.ok) return fail(res.status, { error: await res.text() });
		return { success: true };
	},
	sync: async ({ request, fetch }) => {
		const data = await request.formData();
		const res = await postJSON(
			fetch,
			`/public-documents/${encodeURIComponent(String(data.get('id')))}/sync/`,
			{ version: data.get('version') }
		);
		if (!res.ok) return fail(res.status, { error: await res.text() });
		return { success: true };
	},
	setAccess: async ({ request, fetch }) => {
		const data = await request.formData();
		const res = await patchJSON(
			fetch,
			`/public-documents/${encodeURIComponent(String(data.get('id')))}/`,
			{ access_mode: data.get('access_mode') }
		);
		if (!res.ok) return fail(res.status, { error: await res.text() });
		return { success: true };
	},
	delete: async ({ request, fetch }) => {
		const id = (await request.formData()).get('id');
		const res = await del(fetch, `/public-documents/${id}/`);
		if (!res.ok) return fail(res.status, { error: await res.text() });
		return { success: true };
	}
};
