import { BASE_API_URL } from '#lib/utils/constants.js';
import { error } from '@sveltejs/kit';
import type { RequestHandler } from './$types';

const TIER_TARGETS: Record<string, string[]> = {
	assets: ['asset.security_tier'],
	entities: ['entity.tier', 'entity.ebios_criteria'],
	solutions: ['solution.tier']
};

function tierTargets(model: string) {
	const targets = TIER_TARGETS[model];
	if (!targets) error(404);
	return targets;
}

// What the caller can start to assess this object: forms they may fill
// in-house, else publications they may file against.
export const GET: RequestHandler = async ({ fetch, params }) => {
	const found = await Promise.all(
		tierTargets(params.model).map(async (target) => {
			const query = new URLSearchParams({ target, subject: params.id });
			const res = await fetch(`${BASE_API_URL}/quick-forms/assess-options/?${query}`);
			return res.ok ? ((await res.json()) as { kind: string; id: string }[]) : [];
		})
	);
	const seen = new Set<string>();
	return Response.json(
		found.flat().filter((option) => {
			const key = `${option.kind}:${option.id}`;
			if (seen.has(key)) return false;
			seen.add(key);
			return true;
		})
	);
};

// Start (or resume) an assessment of this object through one of them.
export const POST: RequestHandler = async ({ fetch, params, request }) => {
	tierTargets(params.model);
	const { kind, id } = await request.json();
	const base = kind === 'form' ? 'quick-forms' : 'quick-form-publications';
	const res = await fetch(`${BASE_API_URL}/${base}/${id}/start/`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ subject: params.id })
	});
	return Response.json(await res.json().catch(() => ({})), { status: res.status });
};
