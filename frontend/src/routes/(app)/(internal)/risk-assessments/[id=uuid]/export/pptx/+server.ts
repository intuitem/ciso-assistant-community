import { BASE_API_URL } from '#lib/utils/constants.js';
import { deckExportError } from '#lib/utils/pptxTemplate.js';

import { error } from '@sveltejs/kit';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async ({ fetch, params, url }) => {
	const res = await fetch(
		`${BASE_API_URL}/risk-assessments/${params.id}/risk_assessment_pptx/${url.search}`
	);
	if (!res.ok) {
		error(res.status, await deckExportError(res));
	}

	return new Response(res.body, {
		headers: {
			'Content-Type': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
			'Content-Disposition': res.headers.get('Content-Disposition') ?? 'attachment'
		}
	});
};
