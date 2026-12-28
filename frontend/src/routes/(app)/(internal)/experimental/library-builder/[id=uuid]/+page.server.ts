import { BASE_API_URL } from '#lib/utils/constants.js';
import { fetchAllPages } from '#lib/utils/pagination.js';
import type { PageServerLoad } from './$types';
import { error } from '@sveltejs/kit';

export const load: PageServerLoad = async ({ fetch, params }) => {
	const draftRes = await fetch(`${BASE_API_URL}/library-drafts/${params.id}/`);
	if (!draftRes.ok) {
		throw error(draftRes.status, 'Library draft not found');
	}
	const draft = await draftRes.json();

	// Import sources: every stored library (clone works from builtin too),
	// plus other drafts (a draft is a library document you can borrow from
	// without publishing it first). Streamed: only the import picker needs them.
	const storedLibraries = fetchAllPages<{
		id: string;
		name: string;
		version: number;
		builtin: boolean;
	}>(fetch, `${BASE_API_URL}/stored-libraries/?ordering=name`)
		.then((libraries) =>
			libraries.map(({ id, name, version, builtin }) => ({ id, name, version, builtin }))
		)
		.catch(() => []);
	const otherDrafts = fetchAllPages<{ id: string; name: string }>(
		fetch,
		`${BASE_API_URL}/library-drafts/?ordering=name`
	)
		.then((drafts) =>
			drafts.filter((d) => d.id !== params.id).map(({ id, name }) => ({ id, name }))
		)
		.catch(() => []);

	return { draft, storedLibraries, otherDrafts };
};
