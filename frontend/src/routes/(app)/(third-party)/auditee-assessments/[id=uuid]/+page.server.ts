import { handleErrorResponse, nestedWriteFormAction } from '#lib/utils/actions.js';
import { BASE_API_URL } from '#lib/utils/constants.js';
import { getModelInfo } from '#lib/utils/crud.js';
import { suggestEvidenceName } from '#lib/utils/helpers.js';
import { formatSelectFieldData } from '#lib/utils/load.js';
import { safeTranslate } from '#lib/utils/i18n.js';
import { fetchAllPages } from '#lib/utils/pagination.js';
import { editedLinks } from '#lib/utils/requirementLinks.js';
import { modelSchema } from '#lib/utils/schemas.js';
import { m } from '#paraglide/messages.js';
import { error, fail, type Actions } from '@sveltejs/kit';
import { setFlash } from 'sveltekit-flash-message/server';
import { message, superValidate } from 'sveltekit-superforms';
import { zod4 as zod } from 'sveltekit-superforms/adapters';
import { z } from 'zod';
import type { ModelInfo } from '#lib/utils/types.js';
import { fetchVendorAssignees } from '#lib/utils/vendorTasks.js';
import type { PageServerLoad } from './$types';

export const load = (async ({ fetch, params, locals }) => {
	// params.id is the assignment ID
	const assignmentId = params.id;

	// Fetch the assignment
	const assignmentRes = await fetch(`${BASE_API_URL}/requirement-assignments/${assignmentId}/`);
	if (!assignmentRes.ok) {
		throw error(assignmentRes.status, assignmentRes.statusText);
	}
	const assignmentResult = await assignmentRes.json();
	const assignment = {
		id: assignmentResult.id,
		status: assignmentResult.status,
		events: assignmentResult.events ?? [],
		lastSubmission: assignmentResult.last_submission ?? null,
		actor: assignmentResult.actor ?? []
	};

	// Derive the compliance assessment from the assignment
	const caId = assignmentResult.compliance_assessment.id;
	const URLModel = 'compliance-assessments';
	const endpoint = `${BASE_API_URL}/${URLModel}/${caId}/`;

	const res = await fetch(endpoint);
	if (!res.ok) {
		throw error(res.status, await res.text());
	}
	const compliance_assessment = await res.json();

	const tableModeRes = await fetch(
		`${BASE_API_URL}/requirement-assignments/${assignmentId}/requirements_list/`
	);
	if (!tableModeRes.ok) {
		throw error(tableModeRes.status, tableModeRes.statusText);
	}
	const tableMode = await tableModeRes.json();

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

	const taskTemplateModel = getModelInfo('task-templates');
	const taskTemplateCreateSchema = modelSchema('task-templates');
	// TaskTemplateForm reads `model.selectOptions['status']` unguarded, so the options
	// have to be resolved here or opening the modal throws.
	const taskTemplateSelectOptions: Record<string, any> = {};
	if (taskTemplateModel.selectFields) {
		await Promise.all(
			taskTemplateModel.selectFields.map(async (selectField) => {
				const res = await fetch(`${BASE_API_URL}/task-templates/${selectField.field}/`);
				if (res.ok) {
					taskTemplateSelectOptions[selectField.field] = formatSelectFieldData(
						await res.json(),
						selectField
					);
				}
			})
		);
	}
	taskTemplateModel.selectOptions = taskTemplateSelectOptions;
	const scoreSchema = z.object({
		is_scored: z.boolean().optional(),
		score: z.number().optional().nullable(),
		documentation_score: z.number().optional().nullable()
	});

	// The requirements all live in the audit's folder: one lookup serves them all.
	// getUser(), not locals.user: the layout load that sets it runs alongside this one.
	const vendorAssignees = await fetchVendorAssignees(
		fetch,
		tableMode.requirement_assessments[0]?.folder,
		!!(await locals.getUser())?.is_third_party
	);

	const requirement_assessments = await Promise.all(
		tableMode.requirement_assessments.map(async (requirementAssessment) => {
			const measureInitialData = {
				requirement_assessments: [requirementAssessment.id],
				folder: requirementAssessment.folder.id
			};
			const measureCreateForm = await superValidate(measureInitialData, zod(measureCreateSchema), {
				errors: false
			});
			const evidenceSuggestedName = suggestEvidenceName(
				requirementAssessment.requirement?.ref_id,
				requirementAssessment.requirement?.name,
				evidenceNames
			);
			const evidenceInitialData = {
				requirement_assessments: [requirementAssessment.id],
				folder: requirementAssessment.folder.id,
				...(evidenceSuggestedName ? { name: evidenceSuggestedName } : {})
			};
			// The requirement assessment's folder is the enclave for a third-party
			// audit, so a task the respondent raises stays inside it.
			const taskTemplateCreateForm = await superValidate(
				{
					requirement_assessments: [requirementAssessment.id],
					folder: requirementAssessment.folder.id,
					assigned_to: vendorAssignees
				},
				zod(taskTemplateCreateSchema),
				{ errors: false }
			);
			const evidenceCreateForm = await superValidate(
				evidenceInitialData,
				zod(evidenceCreateSchema),
				{
					errors: false
				}
			);
			const observationBuffer = requirementAssessment.observation;
			const scoreForm = await superValidate(
				{
					is_scored: requirementAssessment.is_scored,
					score: requirementAssessment.score,
					documentation_score: requirementAssessment.documentation_score
				},
				zod(scoreSchema)
			);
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
				taskTemplateCreateForm,
				observationBuffer,
				scoreForm,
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
		requirement_assessments,
		requirements,
		measureModel,
		evidenceModel,
		evidenceNames,
		taskTemplateModel,
		assignment,
		viewerRole: tableMode.viewer_role ?? 'respondent',
		title: compliance_assessment.name
	};
}) satisfies PageServerLoad;

export const actions: Actions = {
	assignmentStatus: async ({ fetch, params }) => {
		const res = await fetch(`${BASE_API_URL}/requirement-assignments/${params.id}/`);
		return { status: res.ok ? (await res.json()).status : null };
	},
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
		return { status: res.status, body: await res.json() };
	},
	updateTaskTemplateStatus: async (event) => {
		const { id, status } = await event.request.json();
		const res = await event.fetch(`${BASE_API_URL}/task-templates/${id}/`, {
			method: 'PATCH',
			body: JSON.stringify({ status })
		});
		return { status: res.status, body: await res.json() };
	},
	createEvidence: async (event) => {
		const result = await nestedWriteFormAction({ event, action: 'create' });
		if (result.form) return { form: result.form, newEvidence: result.form.message.object };
		else return result;
	},
	createAppliedControl: async (event) => {
		return nestedWriteFormAction({ event, action: 'create' });
	},
	createTaskTemplate: async (event) => {
		return nestedWriteFormAction({ event, action: 'create' });
	},
	update: async (event) => {
		const schema = modelSchema('requirement-assessments');
		const id = event.url.searchParams.get('id');
		if (!id) return fail(400, { form: await superValidate(event.request, zod(schema)) });

		const form = await superValidate(event.request, zod(schema));
		if (!form.valid) return fail(400, { form });

		const formData: Record<string, any> = editedLinks(event.url, form.data);
		for (const key of ['status', 'result', 'extended_result', 'respondent_alignment']) {
			if (formData[key] === '' || formData[key] === null) delete formData[key];
		}

		const endpoint = `${BASE_API_URL}/requirement-assessments/${id}/`;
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
		return message(form, { object });
	},
	// The reviewer's half of the loop, through the same endpoint the assignments board
	// uses: the state machine stays the only authority.
	reviewAssignment: async (event) => {
		const formData = await event.request.formData();
		const endpoint = `${BASE_API_URL}/requirement-assignments/${event.params.id}/set_status/`;
		const res = await event.fetch(endpoint, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({
				status: formData.get('status'),
				reviewer_observation: formData.get('reviewer_observation') ?? ''
			})
		});
		let body;
		try {
			body = await res.json();
		} catch {
			body = { error: res.statusText };
		}
		return { submitStatus: res.status, submitBody: body };
	},
	submitAssignment: async (event) => {
		const endpoint = `${BASE_API_URL}/requirement-assignments/${event.params.id}/set_status/`;
		const res = await event.fetch(endpoint, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ status: 'submitted' })
		});
		let body;
		try {
			body = await res.json();
		} catch {
			body = { error: res.statusText };
		}
		return { submitStatus: res.status, submitBody: body };
	}
};
