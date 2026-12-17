import { BASE_API_URL } from '#lib/utils/constants.js';
import { error, fail } from '@sveltejs/kit';

import type { Actions, PageServerLoad } from './$types';

export const load = (async ({ fetch, url }) => {
	const params = new URLSearchParams();
	const folder = url.searchParams.get('folder');
	if (folder) params.set('folder', folder);
	if (url.searchParams.get('include_done') === 'true') params.set('include_done', 'true');

	const res = await fetch(`${BASE_API_URL}/applied-controls/impact_effort/?${params}`);
	// a failed load must not look like an empty review
	if (!res.ok) error(res.status, 'Could not load the priority review');

	return {
		title: 'priorityReview',
		controls: await res.json()
	};
}) satisfies PageServerLoad;

// Backend caps one call at BATCH_SIZE_LIMIT (100).
const APPLY_CHUNK = 100;

export const actions: Actions = {
	apply: async ({ fetch, request }) => {
		const form = await request.formData();
		let items: unknown;
		try {
			items = JSON.parse(String(form.get('items') ?? '[]'));
		} catch {
			return fail(400, { error: 'invalidItems' });
		}
		if (!Array.isArray(items) || !items.length) return fail(400, { error: 'invalidItems' });
		let updated = 0;
		let skipped = 0;
		for (let i = 0; i < items.length; i += APPLY_CHUNK) {
			let res: Response;
			try {
				res = await fetch(`${BASE_API_URL}/applied-controls/apply_priority_suggestions/`, {
					method: 'POST',
					headers: { 'Content-Type': 'application/json' },
					body: JSON.stringify({ items: items.slice(i, i + APPLY_CHUNK) })
				});
			} catch (e) {
				// Transport error: this chunk's outcome is unknown, report only confirmed saves.
				console.error('priority review: apply chunk failed', e);
				return fail(503, { error: 'anErrorOccurred', updated });
			}
			const body = await res.json().catch(() => ({}));
			// Earlier chunks are saved: report them, so the reload shows the real state.
			if (!res.ok) return fail(res.status, { error: body?.error ?? 'anErrorOccurred', updated });
			updated += body.updated ?? 0;
			skipped += body.skipped ?? 0;
		}
		return { updated, skipped };
	}
};
