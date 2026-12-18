import { BASE_API_URL } from '#lib/utils/constants.js';
import { error } from '@sveltejs/kit';
import type { RequestHandler } from './$types';

const CONTENT_TYPES: Record<string, string> = {
	pdf: 'application/pdf',
	xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
	csv: 'text/csv; charset=utf-8',
	md: 'text/markdown; charset=utf-8'
};

const PASSED_THROUGH = [
	'include_controls',
	'include_metadata',
	'include_descriptions',
	// public extract, typed in SoaExtractModal
	'extract',
	'organization',
	'standard',
	'scope',
	'version',
	'certificate',
	'contact'
];

export const GET: RequestHandler = async ({ fetch, url }) => {
	const complianceAssessmentId = url.searchParams.get('compliance_assessment');
	if (!complianceAssessmentId) {
		error(400, 'Missing compliance_assessment parameter');
	}
	const format = url.searchParams.get('format') ?? 'xlsx';
	if (!Object.hasOwn(CONTENT_TYPES, format)) {
		error(400, 'Unsupported export format');
	}
	const params = new URLSearchParams({ export: format });
	const riskAssessments = url.searchParams.get('risk_assessments');
	const implementationGroups = url.searchParams.get('implementation_groups');
	if (riskAssessments) params.set('risk_assessment_ids', riskAssessments);
	if (implementationGroups) params.set('implementation_groups', implementationGroups);
	for (const key of PASSED_THROUGH) {
		const value = url.searchParams.get(key);
		if (value) params.set(key, value);
	}

	const res = await fetch(
		`${BASE_API_URL}/compliance-assessments/${complianceAssessmentId}/soa/?${params}`
	);
	if (!res.ok) {
		error(res.status, 'Error exporting the Statement of Applicability');
	}
	return new Response(await res.blob(), {
		headers: {
			'Content-Type': CONTENT_TYPES[format],
			'Content-Disposition':
				res.headers.get('Content-Disposition') ?? `attachment; filename="soa.${format}"`
		}
	});
};
