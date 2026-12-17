import { BASE_API_URL } from '#lib/utils/constants.js';
import { fetchAllByIds, fetchAllPages } from '#lib/utils/pagination.js';
import { patchJSON } from '#lib/utils/portalApi.js';
import { PortalSettingsSchema } from '#lib/utils/schemas.js';
import { error, fail, redirect, type Actions } from '@sveltejs/kit';
import { superValidate } from 'sveltekit-superforms';
import { zod4 as zod } from 'sveltekit-superforms/adapters';
import type { PageServerLoad } from './$types';

const forbiddenAsEmpty = (e: any): Record<string, any>[] => {
	if (e?.status !== 403) throw e;
	return [];
};

export const load: PageServerLoad = async ({ params, fetch, locals }) => {
	if (!(await locals.getFeatureFlags())?.custom_portals) redirect(302, '/');
	const res = await fetch(`${BASE_API_URL}/portals/${encodeURIComponent(params.id)}/`);
	if (!res.ok) error(res.status === 404 ? 404 : 500, 'Portal not found');
	const portal = await res.json();
	const controlIds: string[] = [
		...new Set<string>(
			(portal.content?.sections ?? [])
				.flatMap((s: any) => s.items ?? [])
				.filter((i: any) => i.kind === 'control' && i.target?.control)
				.map((i: any) => i.target.control)
		)
	];
	const documentsEnabled = !!(await locals.getFeatureFlags())?.document_management;
	const [
		publicDocuments,
		snapshots,
		rawFrameworks,
		rawQuickForms,
		rawActors,
		rawPublications,
		catalogRes,
		contractors,
		sourceControls
	] = await Promise.all([
		fetchAllPages(fetch, `${BASE_API_URL}/public-documents/`),
		fetchAllPages(fetch, `${BASE_API_URL}/framework-snapshots/`),
		fetchAllPages(fetch, `${BASE_API_URL}/frameworks/`),
		(await locals.getFeatureFlags())?.quick_forms
			? fetchAllPages(fetch, `${BASE_API_URL}/quick-forms/`)
			: Promise.resolve([]),
		(await locals.getFeatureFlags())?.quick_forms
			? // Static options also resolve the saved reviewers: a deactivated one
				// missing from the list would be dropped from its tile.
				fetchAllPages(fetch, `${BASE_API_URL}/actors/?is_third_party=false&include_inactive=true`)
			: Promise.resolve([]),
		(await locals.getFeatureFlags())?.quick_forms
			? fetchAllPages(fetch, `${BASE_API_URL}/quick-form-publications/`)
			: Promise.resolve([]),
		documentsEnabled
			? fetch(`${BASE_API_URL}/document-containers/catalog/`).catch(() => null)
			: Promise.resolve(null),
		// Only for the import button: an author who cannot read them simply has none.
		portal.is_public && (await locals.getFeatureFlags())?.privacy
			? fetchAllPages(fetch, `${BASE_API_URL}/privacy/data-contractors/`).catch(forbiddenAsEmpty)
			: Promise.resolve([]),
		// Where the published controls stand today. Those the author cannot read are missing.
		fetchAllByIds(fetch, `${BASE_API_URL}/applied-controls/`, controlIds).catch(forbiddenAsEmpty)
	]).catch((e) => {
		error(e?.status ?? 500, 'Failed to load portal data');
	});
	const frameworks = rawFrameworks.map((f: any) => ({
		id: f.id,
		name: f.name,
		implementation_groups_definition: f.implementation_groups_definition ?? [],
		effective_field_visibility: f.effective_field_visibility ?? null
	}));
	const quickForms = rawQuickForms.map((f: any) => ({ id: f.id, name: f.name }));
	// `type` distinguishes a person from a team or an entity — a reviewer list that
	// does not say which is which is a list of ambiguous names.
	const actors = rawActors.map((a: any) => ({
		id: a.id,
		name: a.str ?? a.name,
		type: a.type ?? ''
	}));
	const publications = rawPublications.map((p: any) => ({ id: p.id, name: p.name }));
	const settingsForm = await superValidate(
		{
			enabled: portal.enabled,
			is_default: portal.is_default,
			order: portal.order,
			audience_groups: (portal.audience_groups ?? []).map((g: { id: string }) => g.id),
			is_public: portal.is_public,
			is_primary: portal.is_primary,
			access_terms: portal.access_terms,
			access_link_days: portal.access_link_days,
			branding: portal.branding ?? {}
		},
		zod(PortalSettingsSchema)
	);
	const documentCatalog: { id: string; name: string; ref_id: string; document_type: string }[] =
		catalogRes?.ok
			? (await catalogRes.json()).map((c: any) => ({
					id: c.id,
					name: c.name,
					ref_id: c.ref_id,
					document_type: c.document_type
				}))
			: [];
	return {
		title: portal.name,
		portal,
		settingsForm,
		documentCatalog,
		subprocessors: contractors
			.filter((c: any) => c.relationship_type === 'privacy_sub_processor')
			.map(({ name, entity, description, country }: any) => ({
				name,
				entity,
				description,
				country
			})),
		controlStatuses: Object.fromEntries(sourceControls.map((c: any) => [c.id, c.status])) as Record<
			string,
			string
		>,
		publicDocuments,
		snapshots,
		frameworks,
		quickForms,
		actors,
		publications,
		quickFormsEnabled: !!(await locals.getFeatureFlags())?.quick_forms,
		documentsEnabled
	};
};

const patchPortal = (fetch: typeof globalThis.fetch, id: string, body: unknown) =>
	patchJSON(fetch, `/portals/${encodeURIComponent(id)}/`, body);

export const actions: Actions = {
	uploadDocument: async ({ request, fetch }) => {
		const data = await request.formData();
		const file = data.get('file');
		if (!(file instanceof File) || file.size === 0) return fail(400, { error: 'File required' });
		const name = ((data.get('name') as string) || '').trim() || file.name;
		const folder = data.get('folder') as string;
		const body = new FormData();
		body.append('name', name);
		body.append('file', file);
		if (folder) body.append('folder', folder);
		const res = await fetch(`${BASE_API_URL}/public-documents/`, { method: 'POST', body });
		if (!res.ok) return fail(res.status, { error: await res.text() });
		const doc = await res.json();
		return { uploaded: { id: doc.id, name: doc.name, token: doc.token } };
	},
	saveContent: async ({ params, request, fetch }) => {
		const payload = (await request.formData()).get('payload') as string;
		let content;
		try {
			content = JSON.parse(payload);
		} catch {
			return fail(400, { error: 'Invalid payload' });
		}
		const res = await patchPortal(fetch, params.id!, { content });
		if (!res.ok) return fail(res.status, { error: await res.text() });
		return { success: true };
	},
	updateMeta: async ({ params, request, fetch }) => {
		const name = ((await request.formData()).get('name') as string)?.trim();
		if (!name) return fail(400, { error: 'Name required' });
		const res = await patchPortal(fetch, params.id!, { name });
		if (!res.ok) return fail(res.status, { error: await res.text() });
		return { success: true };
	},
	setStatus: async ({ params, request, fetch }) => {
		const status = (await request.formData()).get('status');
		const res = await patchPortal(fetch, params.id!, { status });
		if (!res.ok) return fail(res.status, { error: await res.text() });
		return { success: true };
	},
	updateSettings: async ({ params, request, fetch }) => {
		const form = await superValidate(request, zod(PortalSettingsSchema));
		if (!form.valid) return fail(400, { form });
		const body: Record<string, unknown> = {
			enabled: form.data.enabled,
			is_default: form.data.is_default,
			order: form.data.order,
			audience_groups: form.data.audience_groups ?? [],
			is_public: form.data.is_public,
			is_primary: form.data.is_primary
		};
		// Only authored on public portals; omit them otherwise so saving an internal
		// portal's settings can't wipe what was set while it was public.
		if (form.data.is_public) {
			body.branding = form.data.branding ?? {};
			body.access_terms = form.data.access_terms;
			body.access_link_days = form.data.access_link_days;
		}
		const res = await patchPortal(fetch, params.id!, body);
		if (!res.ok) return fail(res.status, { error: await res.text() });
		return { form };
	},
	regeneratePublicToken: async ({ params, fetch }) => {
		const res = await fetch(
			`${BASE_API_URL}/portals/${encodeURIComponent(params.id)}/regenerate-public-token/`,
			{
				method: 'POST'
			}
		);
		if (!res.ok) return fail(res.status, { error: await res.text() });
		return { success: true };
	},
	duplicate: async ({ params, fetch }) => {
		const res = await fetch(`${BASE_API_URL}/portals/${encodeURIComponent(params.id)}/duplicate/`, {
			method: 'POST'
		});
		if (!res.ok) return fail(res.status, { error: await res.text() });
		redirect(303, `/portal-editor/${(await res.json()).id}`);
	}
};
