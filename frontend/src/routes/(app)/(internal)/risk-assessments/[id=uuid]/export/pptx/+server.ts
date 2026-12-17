import { BASE_API_URL } from '#lib/utils/constants.js';
import { deckExportError } from '#lib/utils/pptxTemplate.js';
import { contentDispositionHeader } from '#lib/utils/contentDisposition.js';
import { error } from '@sveltejs/kit';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async ({ fetch, params, url }) => {
	const URLModel = 'risk-assessments';
	const endpoint = `${BASE_API_URL}/${URLModel}/${params.id}/risk_assessment_pptx/${url.search}`;

	const risk_assessment = await fetch(`${BASE_API_URL}/${URLModel}/${params.id}/`).then((res) =>
		res.json()
	);

	const res = await fetch(endpoint);
	if (!res.ok) {
		error(res.status, await deckExportError(res));
	}

	const fileName = `RA-${risk_assessment.name}-${
		risk_assessment.version
	}-${new Date().toISOString()}.pptx`;

	return new Response(await res.blob(), {
		headers: {
			'Content-Type': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
			'Content-Disposition': contentDispositionHeader(fileName)
		}
	});
};
