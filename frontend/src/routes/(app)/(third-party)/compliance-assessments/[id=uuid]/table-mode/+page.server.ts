import { handleErrorResponse, nestedWriteFormAction } from '#lib/utils/actions.js';
import { BASE_API_URL } from '#lib/utils/constants.js';
import { getModelInfo } from '#lib/utils/crud.js';
import { suggestEvidenceName } from '#lib/utils/helpers.js';
import { fetchAllPages } from '#lib/utils/pagination.js';
import { editedLinks } from '#lib/utils/requirementLinks.js';
import { modelSchema } from '#lib/utils/schemas.js';
import { m } from '#paraglide/messages.js';
import { safeTranslate } from '#lib/utils/i18n.js';
import { fail, type Actions } from '@sveltejs/kit';
import { setFlash } from 'sveltekit-flash-message/server';
import { superValidate } from 'sveltekit-superforms';
import { zod4 as zod } from 'sveltekit-superforms/adapters';
import type { ModelInfo } from '#lib/utils/types.js';
import type { PageServerLoad } from './$types';

export const load = (async ({ fetch, params }) => {
	const URLModel = 'compliance-assessments';
	const endpoint = `${BASE_API_URL}/${URLModel}/${params.id}/`;

	const [compliance_assessment, tableMode, scores] = await Promise.all(
		[endpoint, `${endpoint}requirements_list/`, `${endpoint}global_score/`].map((endpoint) =>
			fetch(endpoint).then((res) => res.json())
		)
	);

	const frameworkId = compliance_assessment.framework?.id;
	if (frameworkId) {
		const frameworkEndpoint = `${BASE_API_URL}/frameworks/${frameworkId}/`;
		const framework = await fetch(frameworkEndpoint).then((res) => res.json());
		compliance_assessment.framework = framework;
	}

	const measureModel = getModelInfo('applied-controls');
	const measureCreateSchema = modelSchema('applied-controls');
	const evidenceModel = getModelInfo('evidences');
	const evidenceCreateSchema = modelSchema('evidences');
	const evidenceFolderId = tableMode.requirement_assessments[0]?.folder?.id;
	const evidenceNames = evidenceFolderId
		? await fetchAllPages<{ name?: unknown }>(
				fetch,
				`${BASE_API_URL}/evidences/?folder=${encodeURIComponent(evidenceFolderId)}`
			)
				.then((rows) =>
					rows
						.map((row) => (typeof row.name === 'string' ? row.name : ''))
						.filter((name) => name.length > 0)
				)
				.catch(() => [])
		: [];

	const requirement_assessments = await Promise.all(
		tableMode.requirement_assessments.map(async (requirementAssessment) => {
			// The requirement_assessments link is a non-rendered field, so it must be
			// baked into the form data here (it can't be passed via additionalInitialData).
			const linkInitialData = {
				requirement_assessments: [requirementAssessment.id],
				folder: requirementAssessment.folder.id
			};
			const measureCreateForm = await superValidate(linkInitialData, zod(measureCreateSchema), {
				errors: false
			});
			const evidenceSuggestedName = suggestEvidenceName(
				requirementAssessment.requirement?.ref_id,
				requirementAssessment.requirement?.name,
				evidenceNames
			);
			const evidenceCreateForm = await superValidate(
				{
					...linkInitialData,
					...(evidenceSuggestedName ? { name: evidenceSuggestedName } : {})
				},
				zod(evidenceCreateSchema),
				{ errors: false }
			);
			const observationBuffer = requirementAssessment.observation;
			const updateSchema = modelSchema('requirement-assessments');
			const updatedModel: ModelInfo = getModelInfo('requirement-assessments');
			const object = {
				...requirementAssessment,
				folder: requirementAssessment.folder.id,
				requirement: requirementAssessment.requirement.id,
				compliance_assessment: requirementAssessment.compliance_assessment.id,
				// Every link field this viewer reads, as ids: the read data holds objects
				// and masks the ones the user cannot see, and the form must send those
				// links back untouched.
				...requirementAssessment.linked_ids
			};
			const updateForm = await superValidate(object, zod(updateSchema), { errors: false });
			return {
				...requirementAssessment,
				measureCreateForm,
				evidenceCreateForm,
				observationBuffer,
				updateForm,
				updatedModel,
				object
			};
		})
	);

	const requirementAssessmentsById = requirement_assessments.reduce(
		(acc, requirementAssessment) => {
			acc[requirementAssessment.requirement] = requirementAssessment;
			return acc;
		},
		{}
	);

	const requirements = tableMode.requirements.map((requirement) => {
		if (requirementAssessmentsById[requirement.id]) {
			return requirementAssessmentsById[requirement.id];
		}
		return requirement;
	});

	return {
		URLModel,
		compliance_assessment,
		scores,
		requirement_assessments,
		requirements,
		measureModel,
		evidenceModel,
		evidenceNames,
		viewerRole: tableMode.viewer_role ?? 'auditor',
		submittedIds: tableMode.submitted_ids ?? [],
		title: m.tableMode()
	};
}) satisfies PageServerLoad;

export const actions: Actions = {
	updateRequirementAssessment: async (event) => {
		const data = await event.request.json();
		const value: { id: string; result: string } = data;
		const URLModel = 'requirement-assessments';
		const endpoint = `${BASE_API_URL}/${URLModel}/${value.id}/`;

		const requestInitOptions: RequestInit = {
			method: 'PATCH',
			body: JSON.stringify(value)
		};

		const res = await event.fetch(endpoint, requestInitOptions);
		const body = await res.json();
		return { status: res.status, body };
	},
	createEvidence: async (event) => {
		const result = await nestedWriteFormAction({ event, action: 'create' });
		return { form: result.form, newEvidence: result.form.message.object };
	},
	createAppliedControl: async (event) => {
		return nestedWriteFormAction({ event, action: 'create' });
	},
	update: async (event) => {
		// Custom update for requirement-assessments. When a select field is hidden
		// by field_visibility the viewer never sets it, so zod defaults it to "",
		// which DRF rejects (e.g. `status: ""` is not a valid enum choice). The
		// requirements_list endpoint that feeds this form already strips fields the
		// viewer can't see (with the correct viewer_role), and the backend re-strips
		// non-editable fields for respondents, so all that's left here is to drop
		// the empty enum defaults before PATCHing.
		const URLModel = 'requirement-assessments';
		const schema = modelSchema(URLModel);
		const id = event.url.searchParams.get('id');
		if (!id) {
			console.error('Missing id parameter in update action');
			return fail(400, { form: await superValidate(event.request, zod(schema)) });
		}
		const endpoint = `${BASE_API_URL}/${URLModel}/${id}/`;
		const form = await superValidate(event.request, zod(schema));

		if (!form.valid) {
			console.error(form.errors);
			return fail(400, { form });
		}

		const formData: Record<string, any> = editedLinks(event.url, form.data);

		for (const key of ['status', 'result', 'extended_result', 'respondent_alignment']) {
			if (formData[key] === '' || formData[key] === null) {
				delete formData[key];
			}
		}

		const response = await event.fetch(endpoint, {
			method: 'PATCH',
			body: JSON.stringify(formData)
		});

		if (!response.ok) return handleErrorResponse({ event, response, form });

		const object = await response.json();
		setFlash(
			{
				type: 'success',
				message: m.successfullySavedObject({
					object: safeTranslate('requirementAssessment').toLowerCase()
				})
			},
			event
		);
		return { form, object };
	}
};
