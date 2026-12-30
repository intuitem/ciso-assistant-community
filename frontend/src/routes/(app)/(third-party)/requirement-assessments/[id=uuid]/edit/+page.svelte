<script lang="ts">
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { FindingSchema, RequirementAssessmentSchema } from '#lib/utils/schemas.js';
	import { getModelInfo } from '#lib/utils/crud.js';
	import type { ActionData, PageData } from './$types';

	import { page } from '$app/state';
	import { goto } from '#lib/utils/breadcrumbs.js';
	import { afterNavigate } from '$app/navigation';
	import AutocompleteSelect from '#lib/components/Forms/AutocompleteSelect.svelte';
	import { setContext } from 'svelte';
	import SuperForm from '#lib/components/Forms/Form.svelte';
	import HiddenInput from '#lib/components/Forms/HiddenInput.svelte';
	import Score from '#lib/components/Forms/Score.svelte';
	import Select from '#lib/components/Forms/Select.svelte';
	import MarkdownField from '#lib/components/Forms/MarkdownField.svelte';
	import CreateModal from '#lib/components/Modals/CreateModal.svelte';
	import ModelTable from '#lib/components/ModelTable/ModelTable.svelte';
	import ScoreControl from '#lib/components/Forms/ScoreControl.svelte';
	import {
		getSecureRedirect,
		getFieldVisibility,
		isFieldVisible,
		isFieldEditable,
		showApplicabilityToggle,
		alignmentColorMap,
		suggestEvidenceName
	} from '#lib/utils/helpers.js';
	import { Progress, Tabs } from '@skeletonlabs/skeleton-svelte';

	import { hideSuggestions } from '#lib/utils/stores.js';
	import { m } from '#paraglide/messages.js';
	import ScorePair from '#lib/components/ComplianceAssessment/ScorePair.svelte';
	import ApplicabilityToggle from '#lib/components/ComplianceAssessment/ApplicabilityToggle.svelte';
	import NotApplicableScores from '#lib/components/ComplianceAssessment/NotApplicableScores.svelte';
	import { canPerformActionOnObject } from '#lib/utils/access-control.js';
	import { countMasked } from '#lib/utils/related-visibility.js';
	import CommentsPanel from '#lib/components/CommentsPanel/CommentsPanel.svelte';

	import Question from '#lib/components/Forms/Question.svelte';
	import List from '#lib/components/List/List.svelte';
	import ConfirmModal from '#lib/components/Modals/ConfirmModal.svelte';
	import SuggestControlsModal from '#lib/components/Modals/SuggestControlsModal.svelte';
	import { zod4 as zod } from 'sveltekit-superforms/adapters';
	import Checkbox from '#lib/components/Forms/Checkbox.svelte';
	import { defaults, superForm } from 'sveltekit-superforms';
	import { getFlash } from 'sveltekit-flash-message';
	import { page as pageStore } from '$app/state';
	import {
		getModalStore,
		type ModalComponent,
		type ModalSettings,
		type ModalStore
	} from '#lib/components/Modals/stores.js';
	import MarkdownRenderer from '#lib/components/MarkdownRenderer.svelte';
	import MappingInferenceView from '#lib/components/ComplianceAssessment/MappingInferenceView.svelte';
	import {
		computeRequirementScoreAndResult,
		formatScoreValue,
		displayScoreColor,
		hasComputedScore,
		resultBadgeStyle,
		filterResultChoices,
		maturityScore,
		roundScore
	} from '#lib/utils/helpers.js';

	interface Props {
		data: PageData;
		form: ActionData;
		[key: string]: any;
	}

	let { data, form, ...rest }: Props = $props();

	const threats = data.requirementAssessment.requirement.associated_threats ?? [];
	const reference_controls =
		data.requirementAssessment.requirement.associated_reference_controls ?? [];
	const annotation = data.requirement.annotation;
	const typical_evidence = data.requirement.typical_evidence;

	const has_threats = threats.length > 0;
	const has_reference_controls = reference_controls.length > 0;

	// Map implementation group ref_ids to their display names
	const implementationGroupsDefinition =
		data.requirementAssessment.compliance_assessment.framework?.implementation_groups_definition ??
		[];

	function getImplementationGroupName(refId: string): string {
		return implementationGroupsDefinition.find((g) => g.ref_id === refId)?.name ?? refId;
	}

	function cancel(): void {
		const url = new URL(window.location.href);
		const nextValue = getSecureRedirect(url.searchParams.get('next'));
		goto(nextValue || complianceAssessmentURL);
	}

	const complianceAssessmentURL = `/compliance-assessments/${data.requirementAssessment.compliance_assessment.id}`;
	const schema = RequirementAssessmentSchema;

	const modalStore: ModalStore = getModalStore();

	function modalMeasureCreateForm(): void {
		const modalComponent: ModalComponent = {
			ref: CreateModal,
			props: {
				form: data.measureCreateForm,
				formAction: '?/createAppliedControl',
				model: data.measureModel,
				debug: false,
				invalidateAll: false,
				origin: 'requirement-assessments',
				suggestions: { reference_control: reference_controls }
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			// Data
			title: safeTranslate('add-' + data.measureModel.localName)
		};
		modalStore.trigger(modal);
	}

	// Off by default: only teams who work this way see the button.
	const canRaiseFinding = $derived(
		!!page.data?.featureflags?.findings_from_requirements &&
			canPerformActionOnObject({
				user: page.data.user,
				action: 'add',
				model: 'finding',
				object: data.requirementAssessment
			})
	);
	// Picking an existing finding edits that finding, so it needs change rather than add.
	const canBindFinding = $derived(
		!!page.data?.featureflags?.findings_from_requirements &&
			canPerformActionOnObject({
				user: page.data.user,
				action: 'change',
				model: 'finding',
				object: data.requirementAssessment
			})
	);

	const flash = getFlash(pageStore);

	async function modalFindingCreateForm(): Promise<void> {
		const openDialog = modalStore.triggerLater();
		// The audit's binder is created on first use, so the finding has somewhere to live
		// and the audit gets its findings list for free.
		const res = await fetch(
			`/requirement-assessments/${data.requirementAssessment.id}/findings-binder`,
			{ method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }
		);
		if (!res.ok) {
			// Never fail silently: a missing route or a permission refusal both land here.
			flash.set({ type: 'error', message: `${m.anErrorOccurred()} (${res.status})` });
			return;
		}
		const binder = await res.json();

		const findingModel = getModelInfo('findings');
		const modalComponent: ModalComponent = {
			ref: CreateModal,
			props: {
				form: defaults(
					{
						findings_assessment: binder.id,
						// The assessment implies the requirement; setting the catalog node too
						// just renders the same thing twice on the finding.
						requirement_assessment: data.requirementAssessment.id
					},
					zod(FindingSchema)
				),
				formAction: '?/createFinding',
				model: findingModel,
				debug: false
			}
		};
		openDialog({
			type: 'component',
			component: modalComponent,
			title: m.raiseFinding()
		});
	}

	function modalTaskTemplateCreateForm(): void {
		const modalComponent: ModalComponent = {
			ref: CreateModal,
			props: {
				form: data.taskTemplateCreateForm,
				formAction: '?/createTaskTemplate',
				model: data.taskTemplateModel,
				invalidateAll: false,
				// A third-party audit lives in an enclave: offer it, else the prefilled
				// domain is not in the picker and shows blank.
				folderContentTypes:
					data.requirementAssessment.folder?.content_type === 'EN' ? ['DO', 'GL', 'EN'] : undefined,
				debug: false
			}
		};
		modalStore.trigger({
			type: 'component',
			component: modalComponent,
			title: m.addTaskTemplate(),
			response: (r: boolean) => {
				if (r) refreshKey = !refreshKey;
			}
		});
	}

	let createdEvidenceNames = $state<string[]>([]);

	function modalEvidenceCreateForm(): void {
		const suggestedName = suggestEvidenceName(data.requirement?.ref_id, data.requirement?.name, [
			...(data.evidenceNames ?? []),
			...createdEvidenceNames
		]);
		const modalComponent: ModalComponent = {
			ref: CreateModal,
			props: {
				form: suggestedName
					? {
							...data.evidenceCreateForm,
							data: { ...data.evidenceCreateForm.data, name: suggestedName }
						}
					: data.evidenceCreateForm,
				formAction: '?/createEvidence',
				model: data.evidenceModel,
				invalidateAll: false,
				debug: false
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			// Data
			title: safeTranslate('add-' + data.evidenceModel.localName)
		};
		modalStore.trigger(modal);
	}

	function modalSecurityExceptionCreateForm(): void {
		const modalComponent: ModalComponent = {
			ref: CreateModal,
			props: {
				form: data.securityExceptionCreateForm,
				formAction: '?/createSecurityException',
				model: data.securityExceptionModel,
				invalidateAll: false,
				debug: false
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			// Data
			title: safeTranslate('add-' + data.securityExceptionModel.localName)
		};
		modalStore.trigger(modal);
	}

	let createAppliedControlsLoading = $state(false);
	let actionableSuggestionsCount = $state<number | null>(null);

	type PreviewItem = { id: string; label: string; status: 'create' | 'reuse' | 'linked' };

	function mapPreviewItems(previewData: any[]): PreviewItem[] {
		return previewData
			.filter((control) => control?.reference_control?.id)
			.map((control) => ({
				id: control.reference_control.id as string,
				label:
					control?.name ||
					control?.reference_control?.str ||
					control?.reference_control?.name ||
					control?.ref_id ||
					'',
				status: (control?.suggestion_status as 'create' | 'reuse' | 'linked') ?? 'create'
			}));
	}

	async function fetchSuggestionsPreview(id: string): Promise<PreviewItem[] | null> {
		try {
			const previewResponse = await fetch(
				`/requirement-assessments/${id}/suggestions/applied-controls?dry_run=true`
			);
			if (previewResponse.ok) {
				return mapPreviewItems(await previewResponse.json());
			}
		} catch (error) {
			console.error('Unable to fetch suggested controls preview', error);
		}
		return null;
	}

	$effect(() => {
		// Re-track whenever the RA's applied_controls change (e.g., after "save and stay"
		// triggers invalidateAll, or after the modal creates/links new controls).
		const _ = data.requirementAssessment.applied_controls;
		if (
			canPerformActionOnObject({
				user: page.data.user,
				action: 'add',
				model: 'appliedcontrol',
				object: data.requirementAssessment
			}) &&
			reference_controls.length > 0
		) {
			fetchSuggestionsPreview(data.requirementAssessment.id).then((items) => {
				if (items) {
					actionableSuggestionsCount = items.filter((i) => i.status !== 'linked').length;
				} else if (actionableSuggestionsCount === null) {
					actionableSuggestionsCount = reference_controls.length;
				}
			});
		}
	});

	async function modalConfirmCreateSuggestedControls(id: string, _name: string, _action: string) {
		if (createAppliedControlsLoading) return;
		createAppliedControlsLoading = true;
		const openDialog = modalStore.triggerLater();
		let previewItems: PreviewItem[] = [];
		const fetched = await fetchSuggestionsPreview(id);
		if (fetched) {
			previewItems = fetched;
		} else {
			previewItems = reference_controls
				.filter((control) => control?.id)
				.map((control) => ({
					id: control.id as string,
					label:
						control?.name ||
						control?.reference_control?.str ||
						control?.reference_control?.name ||
						control?.ref_id ||
						'',
					status: 'create' as const
				}));
		}

		if (previewItems.length === 0) {
			createAppliedControlsLoading = false;
			return;
		}

		const modalComponent: ModalComponent = {
			ref: SuggestControlsModal,
			props: {
				items: previewItems,
				endpoint: `/requirement-assessments/${id}/suggestions/applied-controls`
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			title: m.suggestControls(),
			body: m.createAppliedControlsFromSuggestionsConfirmMessage({
				count: previewItems.filter((i) => i.status !== 'linked').length
			}),
			response: (r: string[] | false | undefined) => {
				createAppliedControlsLoading = false;
				if (Array.isArray(r) && r.length > 0) {
					refreshKey = !refreshKey;
					requirementAssessmentForm.form.update(
						(current: Record<string, any>) => ({
							...current,
							applied_controls: [...current.applied_controls, ...r]
						}),
						{ taint: false }
					);
				}
			}
		};
		openDialog(modal);
	}

	const requirementAssessmentForm = superForm(data.form, {
		dataType: 'json',
		invalidateAll: true,
		applyAction: true,
		resetForm: false,
		validators: zod(schema),
		taintedMessage: m.taintedFormMessage(),
		validationMethod: 'auto'
	});
	// This page edits an existing requirement assessment: its pickers keep the links
	// the user cannot see until removed (a ModelForm on the page sets its own value).
	setContext('formKeepsHiddenLinks', true);

	let mappingInference = $derived(data.requirementAssessment.mapping_inference);

	let requirementAssessmentsList: string[] = $hideSuggestions;

	let hideSuggestion = $state(
		requirementAssessmentsList.includes(data.requirementAssessment.id) ? true : false
	);

	function toggleSuggestions() {
		if (!requirementAssessmentsList.includes(data.requirementAssessment.id)) {
			requirementAssessmentsList.push(data.requirementAssessment.id);
		} else {
			requirementAssessmentsList = requirementAssessmentsList.filter(
				(item) => item !== data.requirementAssessment.id
			);
		}
		hideSuggestion = !hideSuggestion;
		hideSuggestions.set(requirementAssessmentsList);
	}

	// Field visibility — derived so that SvelteKit's data reload (e.g. after the
	// audit's field_visibility is edited in another tab and the user navigates
	// back) refreshes the flags. A plain const would capture a stale reference.
	const fw = $derived(data.requirementAssessment.compliance_assessment.framework);
	const complianceAssessment = $derived(data.requirementAssessment.compliance_assessment);
	const viewerRole: 'respondent' | 'auditor' = $derived(
		data.viewerRole === 'auditor' ? 'auditor' : 'respondent'
	);
	const fieldVis = $derived(getFieldVisibility(complianceAssessment, viewerRole));
	const showAnswers = $derived(fieldVis.showAnswers);
	const showResult = $derived(fieldVis.showResult);
	const showExtendedResult = $derived(fieldVis.showExtendedResult);
	const showStatus = $derived(fieldVis.showStatus);
	const showScore = $derived(fieldVis.showScore);
	const showDocumentationScore = $derived(fieldVis.showDocumentationScore);
	const showObservation = $derived(fieldVis.showObservation);
	const showAppliedControls = $derived(fieldVis.showAppliedControls);
	const showTaskTemplates = $derived(fieldVis.showTaskTemplates);
	const showEvidences = $derived(fieldVis.showEvidences);
	const showRespondentAlignment = $derived(fieldVis.showRespondentAlignment);
	const showComments = $derived(fieldVis.showComments);
	// A field can be visible but read-only for the viewer's role.
	const canEdit = (field: string) =>
		!data.isSubmitted && isFieldEditable(complianceAssessment, field, viewerRole);
	const canEditAnswers = $derived(canEdit('answers'));
	const canEditStatus = $derived(canEdit('status'));
	const canEditResult = $derived(canEdit('result'));
	const canEditExtendedResult = $derived(canEdit('extended_result'));
	const canEditScore = $derived(canEdit('score'));
	const canEditDocumentationScore = $derived(canEdit('documentation_score'));
	const canEditObservation = $derived(canEdit('observation'));
	const canEditAppliedControls = $derived(canEdit('applied_controls'));
	const canEditTaskTemplates = $derived(canEdit('task_templates'));
	const canEditEvidences = $derived(canEdit('evidences'));

	const isAuditor = $derived(viewerRole === 'auditor');
	const canShowAppliedControls = $derived(showAppliedControls && !page.data.user.is_third_party);
	// Same gate as applied controls, on top of the finding permissions.
	const showFindings = $derived(
		(canRaiseFinding || canBindFinding) &&
			isFieldVisible(complianceAssessment, 'findings', viewerRole) &&
			!page.data.user.is_third_party
	);

	function pickDefaultTab(): string {
		if (canShowAppliedControls) return 'applied_controls';
		if (showTaskTemplates) return 'task_templates';
		if (showEvidences) return 'evidences';
		if (showFindings) return 'findings';
		// Security exceptions are auditor-only — not part of the per-CA visibility model.
		if (isAuditor) return 'security_exceptions';
		return 'applied_controls';
	}
	// ?tab= opens a given tab (e.g. evidences from the auditor pre-read), if the user may see it.
	const TAB_SHOWN: Record<string, () => boolean> = {
		applied_controls: () => canShowAppliedControls,
		task_templates: () => showTaskTemplates,
		evidences: () => showEvidences,
		findings: () => showFindings,
		security_exceptions: () => isAuditor
	};
	const askedTab = page.url.searchParams.get('tab') ?? '';
	const openAskedTab = !!TAB_SHOWN[askedTab]?.();
	let group = $state(openAskedTab ? askedTab : pickDefaultTab());
	let tabsEl: HTMLElement | undefined = $state();
	// After SvelteKit's own scroll to the top, on a client-side visit too.
	// ?focus=result lands on the result field (assess or justify from the auditor pre-read).
	afterNavigate(() => {
		if (page.url.searchParams.get('focus') === 'result')
			document.querySelector('[data-testid="result-field"]')?.scrollIntoView({ block: 'center' });
		else if (openAskedTab) tabsEl?.scrollIntoView({ block: 'start' });
	});

	// Refresh AutompleteSelect to assign created applied control/evidence
	let refreshKey = $state(false);

	let formStore = $derived(requirementAssessmentForm.form);
	const tabFormData = requirementAssessmentForm.form;
	// The form keeps links the user cannot see so a save preserves them; badges count only the visible ones.
	const hiddenLinks = $derived(
		Object.fromEntries(
			['applied_controls', 'task_templates', 'evidences', 'security_exceptions'].map((field) => {
				const visible = new Set((data.requirementAssessment[field] ?? []).map((o: any) => o?.id));
				return [
					field,
					new Set((data.form.data[field] ?? []).filter((id: string) => !visible.has(id)))
				];
			})
		)
	);
	// Entering a score is what makes a requirement scored (as in table mode).
	function markScored() {
		requirementAssessmentForm.form.update((d) => ({ ...d, is_scored: true }));
	}

	// Score-only audits mark N/A through the applicability toggle. The form's
	// result starts from the requirement's applicability (see +page.server.ts),
	// so it reads the same whether compliance is shown or not.
	const applicabilityToggle = $derived(
		page.data.compliance_assessment_score.scoring_enabled &&
			showApplicabilityToggle(complianceAssessment, viewerRole)
	);
	const formNotApplicable = $derived($formStore.result === 'not_applicable');
	function setApplicability(result: 'not_assessed' | 'not_applicable') {
		requirementAssessmentForm.form.update((d) => ({ ...d, result }));
	}

	$effect(() => {
		if (form?.newControls) {
			refreshKey = !refreshKey;
			requirementAssessmentForm.form.update(
				(current: Record<string, any>) => ({
					...current,
					applied_controls: [...current.applied_controls, ...form?.newControls]
				}),
				{ taint: false }
			);
			form.newControls = undefined;
		}
	});

	$effect(() => {
		if (form?.newEvidence) {
			if (typeof form.newEvidenceName === 'string') {
				createdEvidenceNames = [...createdEvidenceNames, form.newEvidenceName];
			}
			refreshKey = !refreshKey;
			requirementAssessmentForm.form.update(
				(current: Record<string, any>) => ({
					...current,
					evidences: [...current.evidences, form?.newEvidence]
				}),
				{ taint: false }
			);
			form.newEvidence = undefined;
		}
	});

	$effect(() => {
		if (form?.newTaskTemplate) {
			refreshKey = !refreshKey;
			requirementAssessmentForm.form.update(
				(current: Record<string, any>) => ({
					...current,
					task_templates: [...(current.task_templates ?? []), form?.newTaskTemplate]
				}),
				{ taint: false }
			);
			form.newTaskTemplate = undefined;
		}
	});

	$effect(() => {
		if (form?.newSecurityException) {
			refreshKey = !refreshKey;
			requirementAssessmentForm.form.update(
				(current: Record<string, any>) => ({
					...current,
					security_exceptions: [...current.security_exceptions, form?.newSecurityException]
				}),
				{ taint: false }
			);
			form.newSecurityException = undefined;
		}
	});

	$effect(() => {
		if (form?.newFinding) {
			refreshKey = !refreshKey;
			requirementAssessmentForm.form.update(
				(current: Record<string, any>) => ({
					...current,
					findings: [...(current.findings ?? []), form?.newFinding]
				}),
				{ taint: false }
			);
			form.newFinding = undefined;
		}
	});

	$effect(() => {
		if (createAppliedControlsLoading === true && form) createAppliedControlsLoading = false;
	});

	let computedScoreAndResult = $derived(
		computeRequirementScoreAndResult(data.requirementAssessment, $formStore.answers)
	);

	let computedResult = $derived(computedScoreAndResult.result);
	let computedScore = $derived(computedScoreAndResult.score);

	// effective_* are resolved server-side via the Node -> CA cascade. They are
	// null when scoring is disabled on the CA.
	const ra = data.requirementAssessment;
	const req = ra.requirement;
	const resolvedMin = ra.effective_min_score ?? page.data.compliance_assessment_score.min_score;
	const resolvedMax = ra.effective_max_score ?? page.data.compliance_assessment_score.max_score;
	const resolvedScoresDef =
		ra.effective_scores_definition ?? page.data.compliance_assessment_score.scores_definition;
</script>

{#if data.requirementAssessment.compliance_assessment.is_locked}
	<div
		class="alert bg-yellow-100 border border-yellow-300 text-yellow-800 px-4 py-3 rounded-lg shadow-sm mb-4"
	>
		<div class="flex items-center">
			<i class="fa-solid fa-lock text-yellow-600 mr-2"></i>
			<span class="font-medium">{m.lockedAssessment()}</span>
			<span class="ml-2 text-sm">{m.lockedRequirementAssessmentMessage()}</span>
		</div>
	</div>
{/if}
<div class="card space-y-2 p-4 bg-surface-50-950 shadow-sm">
	<div class="flex justify-between">
		<div class="flex items-center gap-2">
			<span class="code left h-min">{data.requirement.urn}</span>
			{#if data.requirementAssessment.assessable && typeof data.requirement.weight === 'number' && Number.isFinite(data.requirement.weight) && data.requirement.weight !== 1}
				<span
					class="badge h-fit bg-indigo-100 text-indigo-800 dark:bg-indigo-500/20 dark:text-indigo-300"
				>
					{m.requirementWeight()}: {data.requirement.weight}
				</span>
			{/if}
		</div>
		<a
			class="text-pink-500 hover:text-pink-400"
			href={complianceAssessmentURL}
			aria-label="Go to compliance assessment"><i class="fa-solid fa-turn-up"></i></a
		>
	</div>
	{#if data.requirement?.implementation_groups?.length > 0}
		<div class="mb-2">
			{#each data.requirement.implementation_groups as ig}
				<span class="badge bg-blue-100 text-blue-800 dark:bg-blue-500/20 dark:text-blue-300 mr-2">
					{getImplementationGroupName(ig)}
				</span>
			{/each}
		</div>
	{/if}
	{#if data.requirement.description}
		<div class="font-light text-lg card p-4 preset-tonal-primary">
			<h2 class="font-semibold text-base flex flex-row justify-between">
				<div>
					<i class="fa-solid fa-file-lines mr-2"></i>{m.description()}
				</div>
			</h2>
			<MarkdownRenderer content={data.requirement.description} />
		</div>
	{/if}
	{#if has_threats || has_reference_controls || annotation || mappingInference?.result || typical_evidence}
		<div class="card p-4 preset-tonal-secondary text-sm flex flex-col justify-evenly cursor-auto">
			<h2 class="font-semibold text-base flex flex-row justify-between">
				<div>
					<i class="fa-solid fa-circle-info mr-2"></i>{m.additionalInformation()}
				</div>
				<button onclick={toggleSuggestions}>
					{#if !hideSuggestion}
						<i class="fa-solid fa-eye"></i>
					{:else}
						<i class="fa-solid fa-eye-slash"></i>
					{/if}
				</button>
			</h2>
			{#if !hideSuggestion}
				{#if has_threats || has_reference_controls}
					<div class="my-2 flex flex-col">
						<div class="flex-1">
							{#if reference_controls.length > 0}
								<p class="font-medium">
									<i class="fa-solid fa-gears"></i>
									{m.suggestedReferenceControls()}
								</p>
								<ul class="list-disc ml-4">
									{#each reference_controls as func}
										<li>
											{#if func.id && !page.data.user.is_third_party}
												<a class="anchor" href="/reference-controls/{func.id}">
													{func.str}
												</a>
											{:else}
												<p>{func.str}</p>
											{/if}
										</li>
									{/each}
								</ul>
							{/if}
						</div>
						<div class="flex-1">
							{#if threats.length > 0}
								<p class="font-medium">
									<i class="fa-solid fa-gears"></i>
									{m.threatsCovered()}
								</p>
								<ul class="list-disc ml-4">
									{#each threats as threat}
										<li>
											{#if threat.id && !page.data.user.is_third_party}
												<a class="anchor" href="/threats/{threat.id}">
													{threat.str}
												</a>
											{:else}
												<p>{threat.str}</p>
											{/if}
										</li>
									{/each}
								</ul>
							{/if}
						</div>
					</div>
				{/if}
				{#if annotation}
					<div class="my-2">
						<p class="font-medium">
							<i class="fa-solid fa-pencil"></i>
							{m.annotation()}
						</p>
						<div class="py-1">
							<MarkdownRenderer content={annotation} />
						</div>
					</div>
				{/if}
				{#if typical_evidence}
					<div class="my-2">
						<p class="font-medium">
							<i class="fa-solid fa-pencil"></i>
							{m.typicalEvidence()}
						</p>
						<div class="py-1">
							<MarkdownRenderer content={typical_evidence} />
						</div>
					</div>
				{/if}
				{#if mappingInference?.result}
					<MappingInferenceView {mappingInference} />
				{/if}
			{/if}
		</div>
	{/if}
	<div class="mt-4">
		<SuperForm
			class="flex flex-col"
			_form={requirementAssessmentForm}
			data={data.form}
			action="?/updateRequirementAssessment"
			{...rest}
		>
			{#snippet children({ form, data })}
				{#if canShowAppliedControls || showTaskTemplates || showEvidences || showFindings || isAuditor}
					<div class="card shadow-lg bg-surface-50-950 scroll-mt-28" bind:this={tabsEl}>
						<Tabs
							value={group}
							onValueChange={(e) => {
								group = e.value;
							}}
						>
							<Tabs.List>
								{#if canShowAppliedControls}
									<Tabs.Trigger value="applied_controls" data-testid="applied-controls-tab"
										>{m.appliedControls()}{@render tabCount(
											$tabFormData.applied_controls,
											'applied_controls'
										)}</Tabs.Trigger
									>
								{/if}
								{#if showTaskTemplates}
									<Tabs.Trigger value="task_templates" data-testid="task-templates-tab"
										>{m.taskTemplates()}{@render tabCount(
											$tabFormData.task_templates,
											'task_templates'
										)}</Tabs.Trigger
									>
								{/if}
								{#if showEvidences}
									<Tabs.Trigger value="evidences" data-testid="evidences-tab"
										>{m.evidences()}{@render tabCount(
											$tabFormData.evidences,
											'evidences'
										)}</Tabs.Trigger
									>
								{/if}
								{#if isAuditor}
									<Tabs.Trigger value="security_exceptions"
										>{m.securityExceptions()}{@render tabCount(
											$tabFormData.security_exceptions,
											'security_exceptions'
										)}</Tabs.Trigger
									>
								{/if}
								{#if showFindings}
									<Tabs.Trigger value="findings" data-testid="findings-tab"
										>{m.findings()}</Tabs.Trigger
									>
								{/if}
								<Tabs.Indicator />
							</Tabs.List>
							{#if canShowAppliedControls}
								<Tabs.Content value="applied_controls">
									<div class="flex items-center mb-2 px-2 text-xs space-x-2">
										<i class="fa-solid fa-info-circle"></i>
										<p>{m.requirementAppliedControlHelpText()}</p>
									</div>
									<div class="h-full flex flex-col space-y-2 rounded-container p-4">
										{#if canEditAppliedControls}
											<span class="flex flex-row justify-end items-center space-x-2">
												{#if canPerformActionOnObject( { user: page.data.user, action: 'add', model: 'appliedcontrol', object: data.requirementAssessment } ) && reference_controls.length > 0}
													{@const nothingToSuggest = actionableSuggestionsCount === 0}
													<button
														class="btn self-end shadow-sm
														{nothingToSuggest
															? 'bg-emerald-50 border border-emerald-200 text-emerald-700 cursor-not-allowed pointer-events-none'
															: 'bg-surface-50-950 border border-surface-200-800 text-surface-700-300 hover:bg-surface-100-900 hover:border-surface-300-700'}"
														type="button"
														disabled={nothingToSuggest || createAppliedControlsLoading}
														aria-label={nothingToSuggest
															? m.allSuggestionsApplied()
															: m.suggestControls()}
														onclick={() => {
															modalConfirmCreateSuggestedControls(
																page.data.requirementAssessment.id,
																page.data.requirementAssessment.name,
																'?/createSuggestedControls'
															);
														}}
													>
														{#if createAppliedControlsLoading}
															<Progress value={null}>
																<Progress.Circle class="[--size:--spacing(5)] mr-2">
																	<Progress.CircleTrack />
																	<Progress.CircleRange class="stroke-violet-500" />
																</Progress.Circle>
															</Progress>
															{m.suggestControls()}
														{:else if nothingToSuggest}
															<i class="fa-solid fa-circle-check text-emerald-500 mr-2"></i>
															{m.allSuggestionsApplied()}
														{:else}
															<i class="fa-solid fa-wand-magic-sparkles text-violet-500 mr-2"></i>
															{m.suggestControls()}
														{/if}
													</button>
												{/if}
												<button
													class="btn preset-filled-primary-500 self-end"
													onclick={modalMeasureCreateForm}
													type="button"
												>
													<i class="fa-solid fa-plus mr-2"></i>
													{m.addAppliedControl()}
												</button>
											</span>
											{#key refreshKey}
												<AutocompleteSelect
													multiple
													lazy
													{form}
													optionsEndpoint="applied-controls"
													optionsDetailedUrlParameters={[
														['scope_folder_id', page.data.requirementAssessment.folder.id]
													]}
													optionsExtraFields={[['folder', 'str']]}
													optionsInfoFields={{
														fields: [{ field: 'category', translate: true }],
														position: 'prefix'
													}}
													field="applied_controls"
													placeholder={m.appliedControlsPlaceholder()}
												/>
											{/key}
										{/if}
										<ModelTable
											baseEndpoint="/applied-controls?requirement_assessments={page.data
												.requirementAssessment.id}"
											source={page.data.tables['applied-controls']}
											hideFilters={true}
											URLModel="applied-controls"
											expectedCount={countMasked(page.data.requirementAssessment.applied_controls)}
										/>
									</div>
								</Tabs.Content>
							{/if}
							{#if showTaskTemplates}
								<Tabs.Content value="task_templates">
									<div class="flex items-center mb-2 px-2 text-xs space-x-2">
										<i class="fa-solid fa-info-circle"></i>
										<p>{m.requirementTaskTemplateHelpText()}</p>
									</div>
									<div class="h-full flex flex-col space-y-2 rounded-container p-4">
										{#if canEditTaskTemplates}
											<span class="flex flex-row justify-end items-center">
												<button
													class="btn preset-filled-primary-500 self-end"
													onclick={modalTaskTemplateCreateForm}
													data-testid="add-task-template-button"
													type="button"
												>
													<i class="fa-solid fa-plus mr-2"></i>
													{m.addTaskTemplate()}
												</button>
											</span>
											{#key refreshKey}
												<AutocompleteSelect
													multiple
													lazy
													{form}
													optionsEndpoint="task-templates"
													optionsExtraFields={[['folder', 'str']]}
													optionsDetailedUrlParameters={[
														['scope_folder_id', page.data.requirementAssessment.folder.id]
													]}
													field="task_templates"
												/>
											{/key}
										{/if}
										<ModelTable
											source={page.data.tables['task-templates']}
											hideFilters={true}
											URLModel="task-templates"
											expectedCount={countMasked(page.data.requirementAssessment.task_templates)}
											baseEndpoint="/task-templates?requirement_assessments={page.data
												.requirementAssessment.id}"
										/>
									</div>
								</Tabs.Content>
							{/if}
							{#if showEvidences}
								<Tabs.Content value="evidences">
									<div class="flex items-center mb-2 px-2 text-xs space-x-2">
										<i class="fa-solid fa-info-circle"></i>
										<p>{m.requirementEvidenceHelpText()}</p>
									</div>
									<div class="h-full flex flex-col space-y-2 rounded-container p-4">
										{#if canEditEvidences}
											<span class="flex flex-row justify-end items-center">
												<button
													class="btn preset-filled-primary-500 self-end"
													onclick={modalEvidenceCreateForm}
													type="button"
												>
													<i class="fa-solid fa-plus mr-2"></i>
													{m.addEvidence()}
												</button>
											</span>
											{#key refreshKey}
												<AutocompleteSelect
													multiple
													lazy
													{form}
													optionsEndpoint="evidences"
													optionsExtraFields={[['folder', 'str']]}
													optionsDetailedUrlParameters={[
														['scope_folder_id', page.data.requirementAssessment.folder.id]
													]}
													field="evidences"
												/>
											{/key}
										{/if}
										<ModelTable
											source={page.data.tables['evidences']}
											hideFilters={true}
											URLModel="evidences"
											expectedCount={countMasked(page.data.requirementAssessment.evidences)}
											baseEndpoint="/evidences?requirement_assessments={page.data
												.requirementAssessment.id}"
										/>
									</div>
								</Tabs.Content>
							{/if}
							{#if isAuditor}
								<Tabs.Content value="security_exceptions">
									<div class="h-full flex flex-col space-y-2 rounded-container p-4">
										<span class="flex flex-row justify-end items-center">
											<button
												class="btn preset-filled-primary-500 self-end"
												onclick={modalSecurityExceptionCreateForm}
												type="button"
											>
												<i class="fa-solid fa-plus mr-2"></i>
												{m.addSecurityException()}
											</button>
										</span>
										{#key refreshKey}
											<AutocompleteSelect
												multiple
												lazy
												{form}
												optionsEndpoint="security-exceptions"
												optionsExtraFields={[['folder', 'str']]}
												field="security_exceptions"
											/>
										{/key}
										<ModelTable
											source={page.data.tables['security-exceptions']}
											hideFilters={true}
											URLModel="security-exceptions"
											expectedCount={countMasked(
												page.data.requirementAssessment.security_exceptions
											)}
											baseEndpoint="/security-exceptions?requirement_assessments={page.data
												.requirementAssessment.id}"
										/>
									</div>
								</Tabs.Content>
							{/if}
							{#if showFindings}
								<Tabs.Content value="findings">
									<div class="h-full flex flex-col space-y-2 rounded-container p-4">
										{#if canRaiseFinding}
											<span class="flex flex-row justify-end items-center">
												<button
													class="btn preset-filled-primary-500 self-end"
													onclick={modalFindingCreateForm}
													data-testid="raise-finding-button"
													type="button"
												>
													<i class="fa-solid fa-plus mr-2"></i>
													{m.raiseFinding()}
												</button>
											</span>
										{/if}
										{#key refreshKey}
											{#if canBindFinding}
												<AutocompleteSelect
													multiple
													lazy
													{form}
													optionsEndpoint="findings"
													optionsDetailedUrlParameters={[
														['requirement_assessment', '--'],
														['requirement_assessment', page.data.requirementAssessment.id]
													]}
													optionsExtraFields={[['folder', 'str']]}
													field="findings"
												/>
											{/if}
											<ModelTable
												source={page.data.tables['findings']}
												hideFilters={true}
												URLModel="findings"
												expectedCount={countMasked(page.data.requirementAssessment.findings)}
												baseEndpoint="/findings?requirement_assessment={page.data
													.requirementAssessment.id}"
											/>
										{/key}
									</div>
								</Tabs.Content>
							{/if}
						</Tabs>
					</div>
				{/if}
				<HiddenInput {form} field="folder" />
				<HiddenInput {form} field="requirement" />
				<HiddenInput {form} field="compliance_assessment" />
				<HiddenInput {form} field="nextRequirementAssessmentId" />
				<div class="flex flex-col my-8 space-y-6">
					{#if showAnswers && page.data.requirementAssessment.requirement.questions != null && Object.keys(page.data.requirementAssessment.requirement.questions).length !== 0}
						<div data-testid="answers-field">
							<Question
								{form}
								field="answers"
								disabled={!canEditAnswers}
								questions={page.data.requirementAssessment.requirement.questions}
								label={m.questionSingular()}
							/>
						</div>
					{/if}
					{#if showStatus}
						<div data-testid="status-field">
							<Select
								{form}
								options={page.data.model.selectOptions['status']}
								field="status"
								disabled={!canEditStatus}
								label={m.status()}
								helpText={m.requirementAssessmentStatusHelpText()}
							/>
						</div>
					{/if}
					{#if showRespondentAlignment && page.data.requirementAssessment.respondent_alignment}
						<p class="flex flex-row items-center space-x-4">
							<span class="text-sm italic text-surface-600">{m.respondentAnswered()}:</span>
							<span
								class="badge text-sm font-semibold text-white"
								style="background-color: {alignmentColorMap[
									page.data.requirementAssessment.respondent_alignment
								]}"
							>
								{safeTranslate(page.data.requirementAssessment.respondent_alignment)}
							</span>
						</p>
					{/if}
					{#if showResult}
						<div data-testid="result-field">
							{#if computedResult}
								<p class="flex flex-row items-center space-x-4">
									<span class="font-medium">{m.result()}</span>
									<span
										class="badge text-sm font-semibold"
										style={resultBadgeStyle(computedResult || 'not_assessed')}
									>
										{safeTranslate(computedResult || 'not_assessed')}
									</span>
								</p>
							{:else}
								<Select
									{form}
									options={filterResultChoices(
										page.data.model.selectOptions['result'],
										page.data.settings?.disable_partially_compliant_result,
										data.result
									)}
									field="result"
									disabled={!canEditResult}
									label={m.result()}
									helpText={m.requirementAssessmentResultHelpText()}
								/>
							{/if}
						</div>
					{/if}
					{#if applicabilityToggle}
						<ApplicabilityToggle
							applicable={!formNotApplicable}
							disabled={!canEditScore}
							onChange={setApplicability}
						/>
					{/if}
					{#if showExtendedResult}
						<div data-testid="extended-result-field">
							<Select
								{form}
								options={page.data.model.selectOptions['extended_result']}
								field="extended_result"
								disabled={!canEditExtendedResult}
								label={m.extendedResult()}
								helpText={m.extendedResultHelpText()}
							/>
						</div>
					{/if}
					{#if page.data.compliance_assessment_score.scoring_enabled}
						{#if formNotApplicable}
							<!-- Not applicable, computed score or not: what it counts for, greyed. -->
							<NotApplicableScores
								value={ra.anchored_score}
								min={resolvedMin}
								max={resolvedMax}
								scoresDefinition={resolvedScoresDef}
								showImplementation={showScore}
								showDocumentation={showDocumentationScore &&
									page.data.compliance_assessment_score.show_documentation_score}
								implementationLabel={page.data.compliance_assessment_score.show_documentation_score
									? m.implementationScore()
									: m.score()}
							/>
						{:else if computedScore !== null || hasComputedScore(page.data.requirementAssessment.requirement.questions)}
							{#if showScore}
								<div class="flex flex-col space-y-2" data-testid="score-field">
									<div class="flex flex-row items-center space-x-4">
										<span class="font-medium"
											>{$formStore.is_score_overridden ? m.automaticScore() : m.score()}</span
										>
										<div class="shrink-0 relative">
											<Progress
												value={formatScoreValue(computedScore, resolvedMax, false, resolvedMin)}
												min={0}
												max={100}
											>
												<Progress.Circle class="[--size:--spacing(10)]">
													<Progress.CircleTrack />
													<Progress.CircleRange
														class={displayScoreColor(
															computedScore,
															resolvedMax,
															false,
															resolvedMin
														)}
													/>
												</Progress.Circle>
												<div class="absolute inset-0 flex items-center justify-center">
													<span class="text-xs font-bold">{computedScore ?? '–'}</span>
												</div>
											</Progress>
										</div>
										{#if isAuditor}
											<Checkbox
												{form}
												field="is_score_overridden"
												disabled={!canEditScore}
												label={m.overrideScore()}
												helpText={m.overrideScoreHelpText()}
												checkboxComponent="switch"
											/>
										{/if}
									</div>
									{#if $formStore.is_score_overridden}
										{#if canEditScore}
											<Score
												{form}
												min_score={resolvedMin}
												max_score={resolvedMax}
												scores_definition={resolvedScoresDef}
												field="score"
												label={m.score()}
											/>
										{:else}
											<ScoreControl
												editable={false}
												value={$formStore.score}
												min={resolvedMin}
												max={resolvedMax}
												scoresDefinition={resolvedScoresDef}
												label={m.score()}
											/>
										{/if}
										{#if computedScore !== null && $formStore.score !== computedScore}
											<p class="text-warning-700-300 text-sm flex items-center gap-1">
												<i class="fa-solid fa-triangle-exclamation"></i>
												{m.scoreDeviatesFromAuto({ score: computedScore })}
											</p>
										{/if}
									{/if}
								</div>
							{/if}
						{:else}
							{@const docScoreShown =
								showDocumentationScore &&
								page.data.compliance_assessment_score.show_documentation_score}
							<ScorePair>
								{#snippet implementation()}
									{#if showScore}
										<div class="flex flex-col" data-testid="score-field">
											{#if canEditScore}
												<Score
													{form}
													min_score={resolvedMin}
													max_score={resolvedMax}
													scores_definition={resolvedScoresDef}
													field="score"
													label={page.data.compliance_assessment_score.show_documentation_score
														? m.implementationScore()
														: m.score()}
													onChange={markScored}
												/>
											{:else}
												<ScoreControl
													editable={false}
													value={$formStore.score}
													min={resolvedMin}
													max={resolvedMax}
													scoresDefinition={resolvedScoresDef}
													label={page.data.compliance_assessment_score.show_documentation_score
														? m.implementationScore()
														: m.score()}
												/>
											{/if}
										</div>
									{/if}
								{/snippet}
								{#snippet documentation()}
									{#if docScoreShown}
										{#if canEditDocumentationScore}
											<Score
												{form}
												min_score={resolvedMin}
												max_score={resolvedMax}
												scores_definition={resolvedScoresDef}
												field="documentation_score"
												label={m.documentationScore()}
												isDoc={true}
												onChange={markScored}
											/>
										{:else}
											<ScoreControl
												editable={false}
												value={$formStore.documentation_score}
												min={resolvedMin}
												max={resolvedMax}
												scoresDefinition={resolvedScoresDef}
												label={m.documentationScore()}
												isDoc
											/>
										{/if}
									{/if}
								{/snippet}
							</ScorePair>
							{#if docScoreShown && showScore && $formStore.is_scored && $formStore.score != null}
								<ScoreControl
									editable={false}
									value={roundScore(
										maturityScore($formStore.score, $formStore.documentation_score, resolvedMin)
									)}
									min={resolvedMin}
									max={resolvedMax}
									label={m.maturity()}
								/>
							{/if}
						{/if}
					{/if}

					{#if showObservation}
						<div data-testid="observation-field">
							<MarkdownField
								{form}
								field="observation"
								label={m.observation()}
								disabled={!canEditObservation}
							/>
						</div>
					{/if}
				</div>
				<div
					class="flex flex-row justify-between space-x-4 sticky bottom-0 backdrop-blur-sm pt-4 pb-2 border-t border-surface-200-800"
				>
					<button
						class="btn bg-surface-400-600 text-white font-semibold w-full"
						type="button"
						onclick={cancel}>{m.cancel()}</button
					>
					{#if !page.data.isSubmitted}
						<button
							class="btn preset-filled-secondary-500 font-semibold w-full"
							data-testid="save-no-continue-button"
							type="submit"
							onclick={() =>
								form.form.update((data) => {
									return { ...data, noRedirect: true };
								})}>{m.saveAndContinue()}</button
						>
						{#if page.data.nextRequirementAssessmentId}
							<button
								class="btn preset-tonal-primary font-semibold w-full"
								data-testid="save-and-return-button"
								type="submit"
								onclick={() =>
									form.form.update((data) => {
										return { ...data, noRedirect: false, nextRequirementAssessmentId: null };
									})}>{m.saveAndReturn()}</button
							>
						{/if}
						<button
							class="btn preset-filled-primary-500 font-semibold w-full"
							data-testid="save-button"
							type="submit"
							onclick={() =>
								form.form.update((data) => {
									return {
										...data,
										noRedirect: false,
										nextRequirementAssessmentId: page.data.nextRequirementAssessmentId ?? null
									};
								})}>{page.data.nextRequirementAssessmentId ? m.saveAndNext() : m.save()}</button
						>
					{/if}
				</div>
			{/snippet}
		</SuperForm>
	</div>
	{#if page.data?.featureflags?.comments && showComments}
		<CommentsPanel parentType="requirement_assessment" parentId={data.requirementAssessment.id} />
	{/if}
</div>

{#snippet tabCount(ids: unknown, field: string)}
	{@const count = Array.isArray(ids) ? ids.filter((id) => !hiddenLinks[field]?.has(id)).length : 0}
	{#if count}
		<span class="ml-2 rounded-full px-2 py-0.5 text-xs preset-tonal-secondary">{count}</span>
	{/if}
{/snippet}
