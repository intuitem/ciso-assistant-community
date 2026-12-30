<script lang="ts">
	import { run } from 'svelte/legacy';

	import { applyAction, deserialize } from '$app/forms';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import Question from '#lib/components/Forms/Question.svelte';
	import RadioGroup from '#lib/components/Forms/RadioGroup.svelte';
	import Score from '#lib/components/Forms/Score.svelte';
	import ScoreControl from '#lib/components/Forms/ScoreControl.svelte';
	import MarkdownRenderer from '#lib/components/MarkdownRenderer.svelte';
	import SplashCard from '#lib/components/FrameworkBuilder/SplashCard.svelte';
	import CreateModal from '#lib/components/Modals/CreateModal.svelte';
	import {
		Autosave,
		changeKey,
		type Change,
		type Outcome
	} from '#lib/components/Respondent/autosave.svelte.js';
	import ObservationField from '#lib/components/Respondent/ObservationField.svelte';
	import {
		answerText,
		missingQuestions,
		visibleQuestions
	} from '#lib/components/Respondent/questions.js';
	import ReviewView from '#lib/components/Respondent/ReviewView.svelte';
	import ShowMore from '#lib/components/Respondent/ShowMore.svelte';
	import {
		getModalStore,
		type ModalComponent,
		type ModalSettings,
		type ModalStore
	} from '#lib/components/Modals/stores.js';
	import UpdateModal from '#lib/components/Modals/UpdateModal.svelte';
	import { countMasked, isMaskedPlaceholder } from '#lib/utils/related-visibility.js';
	import {
		complianceResultColorMap,
		complianceResultTailwindColorMap
	} from '#lib/utils/constants.js';
	import {
		displayScoreColor,
		formatScoreValue,
		getFieldVisibility,
		hasComputedResult,
		hasComputedScore,
		resultBadgeStyle,
		isFieldEditable as isFieldEditableHelper,
		showApplicabilityToggle,
		maturityScore,
		roundScore,
		shouldShowAutoQuestion,
		buildAutoAlignmentQuestion,
		alignmentValueFromChoiceUrn,
		choiceUrnFromAlignmentValue,
		alignmentColorMap,
		requirementResultOptions,
		AUTO_ALIGNMENT_QUESTION_URN,
		suggestEvidenceName
	} from '#lib/utils/helpers.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { m } from '#paraglide/messages.js';
	import ScorePair from '#lib/components/ComplianceAssessment/ScorePair.svelte';
	import ApplicabilityToggle from '#lib/components/ComplianceAssessment/ApplicabilityToggle.svelte';
	import NotApplicableScores from '#lib/components/ComplianceAssessment/NotApplicableScores.svelte';
	import { getLocale } from '#paraglide/runtime.js';
	import { formatDate } from '#lib/utils/datetime.js';
	import { Accordion, Progress } from '@skeletonlabs/skeleton-svelte';
	import { superForm, type SuperForm, type SuperValidated } from 'sveltekit-superforms';
	import type { FormDataShape } from '#lib/utils/schemas.js';
	import type { ActionData, PageData } from './$types';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import { updateLinksAction } from '#lib/utils/requirementLinks.js';
	import { afterNavigate, beforeNavigate, goto, refreshAll, replaceState } from '$app/navigation';

	interface Props {
		data: PageData;
		form: ActionData;
	}

	let { data: incoming, form }: Props = $props();
	// SvelteKit hands the next page's data to this page before unmounting it.
	let lastData = incoming;
	const data = $derived.by(() =>
		incoming.compliance_assessment ? (lastData = incoming) : lastData
	);

	// Full list, used for the ToC result counts; the input radio filters per-row.
	const result_options = requirementResultOptions();

	const status_options = [
		{ id: 'to_do', label: m.toDo() },
		{ id: 'in_progress', label: m.inProgress() },
		{ id: 'in_review', label: m.inReview() },
		{ id: 'done', label: m.done() }
	];

	const extended_result_options = [
		{ id: 'major_nonconformity', label: m.majorNonconformity() },
		{ id: 'minor_nonconformity', label: m.minorNonconformity() },
		{ id: 'observation_sensitive_point', label: m.observationSensitivePoint() },
		{ id: 'opportunity_for_improvement', label: m.opportunityForImprovement() },
		{ id: 'good_practice', label: m.goodPractice() }
	];
	let requirementAssessments = $derived(data.requirement_assessments);
	let complianceAssessment = $derived(data.compliance_assessment);

	// Field visibility based on viewer role (respondent if assigned actor, auditor otherwise)
	const fw = $derived(complianceAssessment.framework);
	const viewerRole = $derived((data.viewerRole ?? 'respondent') as 'respondent' | 'auditor');
	const fieldVis = $derived(getFieldVisibility(complianceAssessment, viewerRole));
	const showAnswers = $derived(fieldVis.showAnswers);
	const showResult = $derived(fieldVis.showResult);
	const showScore = $derived(fieldVis.showScore);
	const showDocumentationScore = $derived(fieldVis.showDocumentationScore);
	const showObservation = $derived(fieldVis.showObservation);
	const showAppliedControls = $derived(fieldVis.showAppliedControls);
	const showTaskTemplates = $derived(fieldVis.showTaskTemplates);
	const showEvidences = $derived(fieldVis.showEvidences);
	const showRespondentAlignment = $derived(fieldVis.showRespondentAlignment);
	const showComments = $derived(fieldVis.showComments);
	const showStatus = $derived(fieldVis.showStatus);
	const showExtendedResult = $derived(fieldVis.showExtendedResult);

	// Single assignment — the URL param (params.id) IS the assignment ID
	let assignment = $derived(data.assignment);
	let assignmentStatus = $derived(assignment?.status ?? null);

	let isAuditor = $derived(viewerRole === 'auditor');

	// Back returns where the visit started, remembered per assignment for the tab.
	let cameFrom = $state<string | null>(null);
	afterNavigate(({ from, to, type }) => {
		const key = `assignmentBack:${to?.params?.id}`;
		const origin =
			type !== 'popstate' && from?.url && from.url.pathname !== to?.url.pathname
				? from.url.pathname + from.url.search
				: null;
		try {
			// The first origin wins, so links back here keep it.
			const stored = sessionStorage.getItem(key);
			if (!stored && origin) sessionStorage.setItem(key, origin);
			cameFrom = stored ?? origin ?? cameFrom;
		} catch {
			cameFrom ??= origin;
		}
		// A link to another requirement of the page already open.
		if (from && from.url.pathname === to?.url.pathname) currentId = landing(to.url);
		syncUrl();
	});
	const backHref = $derived(
		cameFrom ??
			(isAuditor ? `/compliance-assessments/${complianceAssessment.id}` : '/auditee-dashboard')
	);

	function isFieldEditable(fieldName: string): boolean {
		if (complianceAssessment.is_locked || complianceAssessment.status === 'in_review') return false;
		if (!isAuditor) {
			if (
				assignmentStatus === 'draft' ||
				assignmentStatus === 'submitted' ||
				assignmentStatus === 'closed'
			)
				return false;
		}
		return isFieldEditableHelper(complianceAssessment, fieldName, viewerRole);
	}

	const canEditResult = $derived(isFieldEditable('result'));
	const canEditScore = $derived(isFieldEditable('score'));
	const canEditDocumentationScore = $derived(isFieldEditable('documentation_score'));
	// Score-only audits mark N/A through the applicability toggle.
	const applicabilityToggle = $derived(
		Boolean(complianceAssessment.scoring_enabled) &&
			showApplicabilityToggle(complianceAssessment, viewerRole)
	);
	// Applicability whether compliance is shown or not: a score-only audit hides
	// `result` and reads `not_applicable`; the toggle keeps both in step.
	function isNotApplicable(ra: Record<string, any>): boolean {
		return 'result' in ra ? ra.result === 'not_applicable' : Boolean(ra.not_applicable);
	}
	function setApplicability(ra: Record<string, any>, result: 'not_assessed' | 'not_applicable') {
		ra.result = result;
		ra.not_applicable = result === 'not_applicable';
		update(ra, 'result');
	}
	const canEditObservation = $derived(isFieldEditable('observation'));
	const canEditAppliedControls = $derived(isFieldEditable('applied_controls'));
	const canEditTaskTemplates = $derived(isFieldEditable('task_templates'));
	// The promise is the point of showing a respondent their tasks, so the panel rides
	// along with the flag rather than needing a page they cannot reach.
	const showCommitment = $derived(!!page.data?.featureflags?.commitment_management);
	const canEditEvidences = $derived(isFieldEditable('evidences'));
	const canEditAnswers = $derived(isFieldEditable('answers'));
	const canEditAlignment = $derived(isFieldEditable('respondent_alignment'));
	const canEditStatus = $derived(isFieldEditable('status'));
	const canEditExtendedResult = $derived(isFieldEditable('extended_result'));

	let canSubmit = $derived(
		!isAuditor && (assignmentStatus === 'in_progress' || assignmentStatus === 'changes_requested')
	);

	// Get latest observation from the most recent changes_requested event
	let reviewerObservation = $derived.by(() => {
		if (assignmentStatus !== 'changes_requested' || !assignment?.events?.length) return null;
		const event = assignment.events.find(
			(e: { event_type: string; event_notes: string | null }) =>
				e.event_type === 'changes_requested' && e.event_notes
		);
		return event?.event_notes ?? null;
	});

	// The round's state, carried by a tag beside the title; the sentence stays as its tooltip.
	const assignmentStatusTag = $derived.by(() => {
		if (isAuditor) return null;
		switch (assignmentStatus) {
			case 'submitted':
				return {
					label: m.submitted(),
					description: m.assignmentSubmittedBanner(),
					icon: 'fa-clock',
					classes: 'preset-tonal-primary'
				};
			case 'closed':
				return {
					label: m.closed(),
					description: m.assignmentClosedBanner(),
					icon: 'fa-check-circle',
					classes: 'preset-tonal-success'
				};
			case 'changes_requested':
				return {
					label: m.reviewChangesRequested(),
					description: m.assignmentChangesRequestedBanner(),
					icon: 'fa-rotate-left',
					classes: 'preset-tonal-error'
				};
			case 'draft':
				return {
					label: m.assignmentAwaitingStart(),
					description: m.assignmentAwaitingStart(),
					icon: 'fa-hourglass',
					classes: 'preset-tonal-surface'
				};
			default:
				return null;
		}
	});

	// In a changes-requested round, the flag count rides on the state tag.
	const flagsInTag = $derived(assignmentStatus === 'changes_requested' && !!assignmentStatusTag);

	// History modal state
	let showHistoryModal = $state(false);

	function openHistoryModal() {
		showHistoryModal = true;
	}

	function closeHistoryModal() {
		showHistoryModal = false;
	}

	// Format event actor name
	function formatEventActor(
		actor: { first_name: string; last_name: string; email: string } | null,
		fallback = '—'
	): string {
		const name = [actor?.first_name, actor?.last_name].filter(Boolean).join(' ');
		return name || actor?.email || fallback;
	}

	const toastStore = getToastStore();

	function submissionErrorMessage(body: Record<string, any> | undefined): string {
		if (body?.error === 'evidenceRequired') {
			const names = (body.missing_evidence ?? [])
				.map((item: Record<string, any>) => item.name || item.ref_id || item.urn)
				.join(', ');
			return m.submissionBlockedMissingEvidence({ requirements: names });
		}
		return body?.error || m.submissionFailed();
	}

	let isSubmitting = $state(false);
	let submittedHere = $state(false);

	async function submitForReview() {
		if (!canSubmit || isSubmitting) return;
		isSubmitting = true;
		try {
			await autosave.flush();
			if (autosave.unsaved) return;
			const response = await fetch(`?/submitAssignment`, { method: 'POST', body: new FormData() });
			const result: any = deserialize(await response.text());
			if (result.type === 'success' && result.data?.submitStatus === 200) {
				submittedHere = true;
				await refreshAll();
				window.scrollTo({ top: 0 });
			} else {
				toastStore.trigger({
					message: submissionErrorMessage(result.data?.submitBody),
					background: 'preset-filled-error-500',
					timeout: 8000
				});
				await checkStatus();
			}
		} catch (error) {
			console.error('Error submitting assignment:', error);
			toastStore.trigger({
				message: m.anErrorOccurred(),
				background: 'preset-filled-error-500',
				timeout: 3000
			});
		} finally {
			isSubmitting = false;
		}
	}

	const canReview = $derived(isAuditor && assignmentStatus === 'submitted');

	async function transitionAssignment(status: string, reviewerObservation = '') {
		isSubmitting = true;
		try {
			await autosave.flush();
			if (autosave.unsaved) {
				toastStore.trigger({
					message: m.changesNotSaved({ count: Object.keys(autosave.changes).length }),
					background: 'preset-filled-error-500',
					timeout: 5000
				});
				return;
			}
			const body = new FormData();
			body.set('status', status);
			body.set('reviewer_observation', reviewerObservation);
			const response = await fetch(`?/reviewAssignment`, { method: 'POST', body });
			const result = deserialize(await response.text());
			if (result.type === 'success' && result.data?.submitStatus === 200) {
				await applyAction(result);
				await refreshAll();
				toastStore.trigger({
					message: m.statusUpdatedSuccessfully(),
					background: 'preset-filled-success-500',
					timeout: 3000
				});
			} else {
				toastStore.trigger({
					message: (result as any).data?.submitBody?.error || m.submissionFailed(),
					background: 'preset-filled-error-500',
					timeout: 5000
				});
			}
		} catch (error) {
			console.error('Error transitioning assignment:', error);
			toastStore.trigger({
				message: m.anErrorOccurred(),
				background: 'preset-filled-error-500',
				timeout: 3000
			});
		} finally {
			isSubmitting = false;
		}
	}

	function handleRequestChanges() {
		// The transition refuses without a note.
		modalStore.trigger({
			type: 'prompt',
			title: m.requestChanges(),
			body: m.reviewerObservation(),
			value: '',
			modalClasses: 'w-full max-w-2xl',
			valueAttr: {
				multiline: true,
				rows: 6,
				required: true,
				placeholder: m.reviewerObservationPlaceholder()
			},
			response: (note: string | false) => {
				if (note === false || !`${note ?? ''}`.trim()) return;
				transitionAssignment('changes_requested', `${note}`.trim());
			}
		});
	}

	function handleCloseAssignment() {
		modalStore.trigger({
			type: 'confirm',
			title: m.closeAssignment(),
			body: m.closeAssignmentConfirm(),
			response: (confirmed: boolean) => {
				if (confirmed) transitionAssignment('closed');
			}
		});
	}

	const requirementHashmap = $derived(
		Object.fromEntries(
			data.requirements.map((requirement: Record<string, any>) => [requirement.id, requirement])
		)
	);

	function requirementOf(requirementAssessment: Record<string, any>): Record<string, any> {
		return (
			requirementHashmap[
				requirementAssessment.requirement?.id ?? requirementAssessment.requirement
			] ?? requirementAssessment
		);
	}

	function requirementLabel(requirement: Record<string, any>): string {
		return requirement.display_short || requirement.ref_id || requirement.name || requirement.urn;
	}

	// An evidence with no file and no link is an empty shell; the API decides and
	// says so in `has_usable_evidence`, so this view cannot drift from it.
	function owesEvidence(requirementAssessment: Record<string, any>): boolean {
		if (!requirementOf(requirementAssessment).evidence_required) return false;
		return !requirementAssessment.has_usable_evidence;
	}

	// --- Navigation items: assessable items + splash screen nodes + section headers ---
	type NavItem =
		| { type: 'assessment'; data: (typeof requirementAssessments)[0] }
		| { type: 'splash'; data: Record<string, any> }
		| { type: 'section'; data: Record<string, any> };

	const assessmentNavItems: NavItem[] = $derived(
		requirementAssessments
			.filter((ra) => ra.assessable)
			.map((ra) => ({ type: 'assessment' as const, data: ra }))
	);

	const splashNavItems: NavItem[] = $derived(
		data.requirements
			.filter((r: Record<string, any>) => r.display_mode === 'splash')
			.map((r: Record<string, any>) => ({ type: 'splash' as const, data: r }))
	);

	const navItems: NavItem[] = $derived.by(() => {
		const sorted = [...assessmentNavItems, ...splashNavItems].sort((a, b) => {
			const orderA =
				a.type === 'assessment'
					? (requirementHashmap[a.data.requirement?.id]?.order_id ?? 0)
					: (a.data.order_id ?? 0);
			const orderB =
				b.type === 'assessment'
					? (requirementHashmap[b.data.requirement?.id]?.order_id ?? 0)
					: (b.data.order_id ?? 0);
			return orderA - orderB;
		});

		// Insert section headers before groups of items sharing the same parent
		const seenParents = new Set<string>();
		const items: NavItem[] = [];
		for (const item of sorted) {
			const parentUrn =
				item.type === 'assessment'
					? requirementHashmap[item.data.requirement?.id]?.parent_urn
					: item.data.parent_urn;
			if (parentUrn && !seenParents.has(parentUrn)) {
				seenParents.add(parentUrn);
				const parentNode = data.requirements.find(
					(r: Record<string, any>) => r.id === parentUrn || r.urn === parentUrn
				);
				if (parentNode && parentNode.display_mode !== 'splash' && !parentNode.assessable) {
					items.push({ type: 'section', data: parentNode });
				}
			}
			items.push(item);
		}
		return items;
	});

	const assessableItems = $derived(
		navItems.filter((item): item is NavItem & { type: 'assessment' } => item.type === 'assessment')
	);

	// Section headers are ToC landmarks: reachable by click, skipped by prev/next.
	const stops = $derived(navItems.flatMap((item, i) => (item.type === 'section' ? [] : [i])));

	const REVIEW = 'review';
	const focusRa = page.url.searchParams.get('ra');
	const focusTask = page.url.searchParams.get('task');

	function landing(url: URL): string | undefined {
		const params = url.searchParams;
		if (!isAuditor && params.get('view') === REVIEW) return REVIEW;
		const asked = navItems.find((item) => item.data.id === params.get('ra'));
		if (asked) return asked.data.id;
		const first = navItems[stops[0]]?.data.id;
		if (isAuditor) return first;
		if (assignmentStatus === 'submitted' || assignmentStatus === 'closed') return REVIEW;
		const flagged =
			assignmentStatus === 'changes_requested' &&
			assessableItems.find((item) => item.data.review_state === 'changes_requested');
		if (flagged) return flagged.data.id;
		if (answeredQuestions === 0) return first;
		return assessableItems.find((item) => missingOf(item.data).length)?.data.id ?? REVIEW;
	}

	let currentId = $state<string>();
	const reviewing = $derived(currentId === REVIEW);
	const currentIndex = $derived.by(() => {
		if (reviewing) return navItems.length;
		const index = navItems.findIndex((item) => item.data.id === currentId);
		return index >= 0 ? index : (stops[0] ?? 0);
	});
	const currentNavItem = $derived(navItems[currentIndex]);
	const currentItem = $derived(currentNavItem?.type === 'assessment' ? currentNavItem.data : null);
	const currentSplashNode = $derived(
		currentNavItem?.type === 'splash' ? currentNavItem.data : null
	);
	const currentSectionNode = $derived(
		currentNavItem?.type === 'section' ? currentNavItem.data : null
	);

	function syncUrl() {
		if (!currentId) return;
		const url = new URL(location.href);
		url.searchParams.delete(reviewing ? 'ra' : 'view');
		url.searchParams.set(reviewing ? 'view' : 'ra', currentId);
		if (currentId !== focusRa) url.searchParams.delete('task');
		if (url.href !== location.href) replaceState(url, page.state);
	}

	// Selecting another item brings the page back to its top.
	function open(id: string, anchor?: string) {
		tocPanelOpen = false;
		if (id !== currentId) {
			currentId = id;
			syncUrl();
			window.scrollTo({ top: 0 });
		}
		if (anchor) {
			tick().then(() =>
				(
					document.querySelector(`[data-question-urn="${CSS.escape(anchor)}"]`) ??
					document.getElementById(anchor)
				)?.scrollIntoView({ block: 'center' })
			);
		}
	}
	function goTo(index: number) {
		const item = navItems[index];
		if (item) open(item.data.id);
	}

	const prevStop = $derived(stops.filter((i) => i < currentIndex).at(-1));
	const nextStop = $derived(stops.find((i) => i > currentIndex));
	function step(dir: 1 | -1) {
		const target = dir > 0 ? nextStop : prevStop;
		if (target !== undefined) goTo(target);
		else if (dir > 0 && !isAuditor) open(REVIEW);
	}

	// --- Progress (question-based when framework has questions, else result-based) ---
	// Framework-less assessable RAs count as 1 virtual auto-question for both roles,
	// so respondent and auditor see the same progress.
	function isFrameworklessAssessableItem(item: { data: Record<string, any> }): boolean {
		if (!item.data.requirement) return false;
		const q = item.data.requirement.questions;
		return (item.data.visible_questions ?? 0) === 0 && (q == null || Object.keys(q).length === 0);
	}
	const totalQuestions = $derived(
		assessableItems.reduce((sum, item) => {
			const visible = item.data.visible_questions ?? 0;
			if (isFrameworklessAssessableItem(item)) return sum + 1;
			return sum + visible;
		}, 0)
	);
	// A requirement without questions is done as the backend's respondent_progress_counts
	// counts it: through the respondent's alignment answer when that field is in use,
	// else through the audit's own content rule (contentDone).
	const alignmentInUse = $derived(
		getFieldVisibility(complianceAssessment, 'respondent').showRespondentAlignment
	);
	const scoreOnlyAudit = $derived(!getFieldVisibility(complianceAssessment, 'auditor').showResult);
	// Compliance when the audit shows it; in a score-only audit, N/A or a score
	// above the minimum. A verdict hidden from this viewer never counts as done.
	function contentDone(ra: Record<string, any>): boolean {
		if (scoreOnlyAudit) {
			const min = ra.effective_min_score ?? complianceAssessment.min_score ?? 0;
			return Boolean(ra.not_applicable) || (ra.score != null && ra.score > min);
		}
		return ra.result != null && ra.result !== 'not_assessed';
	}
	function isUnitDone(ra: Record<string, any>): boolean {
		return alignmentInUse ? Boolean(ra.respondent_alignment) : contentDone(ra);
	}
	const answeredQuestions = $derived(
		assessableItems.reduce((sum, item) => {
			const answered = item.data.answered_questions ?? 0;
			if (isFrameworklessAssessableItem(item)) {
				return sum + (isUnitDone(item.data) ? 1 : 0);
			}
			return sum + answered;
		}, 0)
	);
	const useQuestionProgress = $derived(showAnswers && totalQuestions > 0);
	// Respondents track their own work: when the alignment field is in use,
	// the fallback progress counts their alignment answers, not the results
	// (which the auditor can set independently).
	const useAlignmentProgress = $derived(!isAuditor && showRespondentAlignment);
	// Mirrors the backend auto-map (alignment answer -> result) for ToC dots.
	const alignmentResultEquivalent: Record<string, string> = {
		yes: 'compliant',
		no: 'non_compliant',
		in_progress: 'partially_compliant',
		not_applicable: 'not_applicable'
	};

	const totalAssessable = $derived(assessableItems.length);
	// Per-item completion, mirroring the backend auditee-dashboard rules.
	// This page is respondent-oriented ON PURPOSE: status never drives it,
	// since respondents can neither see nor edit it. A question-bearing
	// requirement completes through its answers (whether or not they compute
	// a result), alignment-driven ones through the respondent's alignment
	// answer, the rest through the audit's content rule (contentDone).
	function isItemDone(item: { data: Record<string, any> }): boolean {
		const visible = item.data.visible_questions ?? 0;
		if (visible > 0) return (item.data.answered_questions ?? 0) >= visible;
		if (useAlignmentProgress) return Boolean(item.data.respondent_alignment);
		return contentDone(item.data);
	}
	const assessedCount = $derived(assessableItems.filter(isItemDone).length);
	const progressPercent = $derived(
		useQuestionProgress
			? Math.round((answeredQuestions / totalQuestions) * 100)
			: totalAssessable > 0
				? Math.round((assessedCount / totalAssessable) * 100)
				: 0
	);
	// --- What is left for the respondent ---
	function missingOf(ra: Record<string, any>): { urn?: string; text: string }[] {
		const questions = requirementOf(ra).questions;
		if (showAnswers && Object.keys(questions ?? {}).length) {
			return missingQuestions(questions, ra.answers).map(({ urn, question }) => ({
				urn,
				text: question.text
			}));
		}
		const answerable =
			(showRespondentAlignment && isFieldEditable('respondent_alignment')) ||
			canEditResult ||
			canEditScore;
		return answerable && !isUnitDone(ra) ? [{ text: getTitle(ra) }] : [];
	}

	const reviewGroups = $derived.by(() => {
		const groups: Parameters<typeof ReviewView>[1]['groups'] = [];
		for (const item of navItems) {
			if (item.type === 'splash') continue;
			if (item.type === 'section' || !groups.length) {
				groups.push({
					id: item.data.id,
					title: item.type === 'section' ? item.data.name : '',
					answered: 0,
					total: 0,
					items: []
				});
				if (item.type === 'section') continue;
			}
			const group = groups[groups.length - 1];
			const ra = item.data as Record<string, any>;
			const requirement = requirementOf(ra);
			const units = ra.visible_questions || 1;
			group.total += units;
			group.answered += ra.visible_questions ? ra.answered_questions : isUnitDone(ra) ? 1 : 0;

			const rows = showAnswers
				? visibleQuestions(requirement.questions, ra.answers).map(({ urn, question }) => ({
						urn,
						text: question.text,
						answer: answerText(question, ra.answers?.[urn]),
						required: question.required !== false
					}))
				: [];
			if (shouldShowAutoQuestion(requirement, viewerRole, complianceAssessment)) {
				rows.push({
					urn: AUTO_ALIGNMENT_QUESTION_URN,
					text: m.areYouAlignedWithThisRequirement(),
					answer: ra.respondent_alignment ? safeTranslate(ra.respondent_alignment) : '',
					required: true
				});
			}
			const details = [
				showResult && { label: m.result(), value: safeTranslate(ra.result ?? 'not_assessed') },
				showScore && ra.is_scored && { label: m.score(), value: String(ra.score ?? '--') },
				showObservation && ra.observation && { label: m.observation(), value: ra.observation }
			].filter(Boolean) as { label: string; value: string }[];
			group.items.push({
				id: ra.id,
				ref: requirement.ref_id ?? '',
				title: getTitle(ra),
				rows,
				missing: missingOf(ra),
				owesEvidence: owesEvidence(ra),
				evidences: showEvidences
					? visibleLinks(ra.evidences).map((e: Record<string, any>) => e.str)
					: [],
				details
			});
		}
		return groups;
	});
	const reviewItems = $derived(
		new Map(reviewGroups.flatMap((group) => group.items.map((item) => [item.id, item] as const)))
	);
	const groupsById = $derived(new Map(reviewGroups.map((group) => [group.id, group])));
	const missingCount = $derived(
		[...reviewItems.values()].reduce((sum, item) => sum + item.missing.length, 0)
	);
	const owedCount = $derived([...reviewItems.values()].filter((item) => item.owesEvidence).length);
	const leftLabel = $derived(
		m.leftToDo({
			items: new Intl.ListFormat(getLocale()).format(
				[
					missingCount ? m.requiredQuestionsCount({ count: missingCount }) : '',
					owedCount ? m.evidenceFilesCount({ count: owedCount }) : ''
				].filter(Boolean)
			)
		})
	);

	function goToNextMissing() {
		const after = [...navItems.slice(currentIndex + 1), ...navItems.slice(0, currentIndex + 1)];
		for (const { data } of after) {
			const item = reviewItems.get(data.id);
			if (item?.missing.length) return open(item.id, item.missing[0].urn);
			if (item?.owesEvidence) return open(item.id, 'requirement-evidence');
		}
	}

	// ToC dot for any section; an owed evidence keeps a compliant dot amber.
	function sectionDotColor(section: Record<string, any>): string {
		if (section.result === '__splash__') return '#a855f7';
		if (useQuestionProgress || section.hasVisibleQuestions) return section.questionColor;
		const result = useAlignmentProgress
			? alignmentResultEquivalent[section.alignment]
			: section.result;
		if (section.owesEvidence && result === 'compliant') return '#f59e0b';
		return complianceResultColorMap[result ?? ''] ?? '#d1d5db';
	}

	// Per-requirement question completion status for ToC dots
	function getQuestionStatus(item: { data: Record<string, any> }): string {
		const visible = item.data.visible_questions ?? 0;
		const answered = item.data.answered_questions ?? 0;
		// An owed evidence keeps the dot amber: submission would be refused.
		const complete = owesEvidence(item.data) ? '#f59e0b' : '#22c55e';
		// Framework-less assessable RA: the same unit rule as the progress (isUnitDone)
		// for both respondent and auditor views so the ToC is accurate for everyone.
		if (isFrameworklessAssessableItem(item)) {
			return isUnitDone(item.data) ? complete : '#d1d5db';
		}
		if (visible === 0) return complete; // no questions = complete
		if (answered >= visible) return complete; // all answered
		if (answered > 0) return '#f59e0b'; // partial (amber)
		return '#d1d5db'; // empty (gray)
	}

	// --- Saving ---
	async function postAction(action: string, body: unknown = {}): Promise<any> {
		const res = await fetch(`?/${action}`, {
			method: 'POST',
			headers: { 'x-sveltekit-action': 'true' },
			body: JSON.stringify(body)
		});
		return deserialize(await res.text());
	}

	let signedOut = $state(false);

	async function send(id: string, patch: Record<string, unknown>): Promise<Outcome> {
		try {
			const result = await postAction('updateRequirementAssessment', { ...patch, id });
			const status = result.type === 'success' ? (result.data?.status ?? 500) : 500;
			signedOut = status === 401 || result.type === 'redirect';
			if (status < 400) return 'saved';
			// Signed out, throttled or failing: worth another try.
			return status >= 500 || signedOut || status === 429 ? 'network' : 'refused';
		} catch {
			return 'network';
		}
	}

	let left = false;
	let reloading = $state(false);
	const autosave = new Autosave(send, async (refused) => {
		if (left) return;
		const pending = Object.values(autosave.changes).some((change) => change.error !== 'refused');
		if (!refused.length && pending) return;
		// A failed reload replaces the page, losing the edits that wait for the network.
		if (!autosave.failed.some((change) => change.error === 'network')) {
			reloading = true;
			try {
				await refreshAll();
			} finally {
				reloading = false;
			}
		}
		refused
			.filter((change) => !change.keep && !(changeKey(change) in autosave.changes))
			.forEach(revert);
	});

	let refusals = $state<Record<string, boolean>>({});
	let fieldResets = $state(0);
	let questionForm: ReturnType<typeof Question> | undefined = $state();
	let alignmentForm: ReturnType<typeof Question> | undefined = $state();

	// The question fields keep their own copy of the answers.
	function syncQuestions() {
		const ra = requirementAssessments.find((ra) => ra.id === currentItem?.id);
		if (!ra) return;
		const answers = answersOf(ra);
		for (const urn of Object.keys(requirementOf(ra).questions ?? {})) {
			questionForm?.setAnswer(urn, answers[urn] ?? null);
		}
		alignmentForm?.setAnswer(
			AUTO_ALIGNMENT_QUESTION_URN,
			choiceUrnFromAlignmentValue(unsavedValue(ra, 'respondent_alignment') || null)
		);
	}
	$effect(() => {
		requirementAssessments;
		untrack(syncQuestions);
	});

	function revert(change: Change) {
		const ra = requirementAssessments.find((ra) => ra.id === change.id);
		if (!ra) return;
		const inQuestion = change.field === 'answers' || change.field === 'respondent_alignment';
		if (inQuestion) refusals[changeKey(change)] = true;
		if (ra.id !== currentItem?.id || !inQuestion) {
			toastStore.trigger({
				message: `${getTitle(ra)}: ${m.changeRefused()}`,
				background: 'preset-filled-error-500',
				timeout: 8000
			});
		}
		if (ra.id !== currentItem?.id) return;
		if (inQuestion) {
			syncQuestions();
		} else {
			delete scoreForms[ra.id];
			delete docScoreForms[ra.id];
			createScoreForms();
			fieldResets += 1;
		}
	}

	function update(
		requirementAssessment: Record<string, any>,
		field: string,
		{ keep = false, delay = 0 } = {}
	) {
		const id = requirementAssessment.id;
		delete refusals[changeKey({ id, field })];
		autosave.save({ id, field, value: requirementAssessment[field], keep }, delay);
	}

	function updateAnswer(requirementAssessment: Record<string, any>, urn: string, value: unknown) {
		const id = requirementAssessment.id;
		const type = requirementOf(requirementAssessment).questions[urn]?.type;
		requirementAssessment.answers[urn] = value;
		delete refusals[changeKey({ id, field: 'answers', urn })];
		autosave.save({ id, field: 'answers', urn, value, keep: type === 'text' || type === 'number' });
	}

	// What is typed but not stored yet wins over the stored value.
	function answersOf(requirementAssessment: Record<string, any>): Record<string, any> {
		const answers = { ...requirementAssessment.answers };
		for (const change of Object.values(autosave.changes)) {
			if (change.id === requirementAssessment.id && change.urn) answers[change.urn] = change.value;
		}
		return answers;
	}
	function unsavedValue(requirementAssessment: Record<string, any>, field: string) {
		const change = autosave.changes[changeKey({ id: requirementAssessment.id, field })];
		return (change ? change.value : requirementAssessment[field]) ?? '';
	}

	async function checkStatus() {
		if (document.visibilityState !== 'visible') return;
		try {
			const result = await postAction('assignmentStatus');
			const status = result.data?.status;
			if (status && status !== assignment.status) await refreshAll();
		} catch {
			// Offline: the next save will say so.
		}
	}

	const openedEditable = untrack(() => canSubmit);
	const lockedMeanwhile = $derived(openedEditable && !canSubmit && !submittedHere);
	const lastSubmission = $derived(assignment.lastSubmission);
	const submitterName = $derived(formatEventActor(lastSubmission?.event_actor, ''));
	const submissionDate = $derived(
		lastSubmission ? formatDate(new Date(lastSubmission.created_at), true, getLocale()) : ''
	);

	function handleBeforeUnload(event: BeforeUnloadEvent) {
		// Text being typed is only saved when its field loses focus.
		(document.activeElement as HTMLElement | null)?.blur();
		if (autosave.unsaved) event.preventDefault();
	}

	beforeNavigate(async (navigation) => {
		(document.activeElement as HTMLElement | null)?.blur();
		if (navigation.willUnload || !autosave.unsaved || !navigation.to) return;
		if (navigation.to.url.pathname === page.url.pathname) return;
		navigation.cancel();
		await autosave.flush();
		if (autosave.unsaved && !confirm(m.leaveWithUnsavedChanges())) return;
		autosave.changes = {};
		if (navigation.type === 'popstate') history.go(navigation.delta);
		else goto(navigation.to.url);
	});

	// --- Modals ---
	const modalStore: ModalStore = getModalStore();

	// Half-finished flags stay on the reviewer's side until the round is sent back.
	const showReviewFlags = $derived(isAuditor || assignmentStatus !== 'submitted');

	// The reviewer's request is in the comments: show the latest one from someone else.
	const flaggedId = $derived(
		!isAuditor && showReviewFlags && showComments && page.data?.featureflags?.comments
			? currentItem?.review_state === 'changes_requested' && currentItem.id
			: null
	);
	let latestComment = $state<Record<string, any> | null>(null);
	$effect(() => {
		latestComment = null;
		if (!flaggedId) return;
		let stale = false;
		fetch(
			`/fe-api/comments?requirement_assessment=${flaggedId}&is_active=true&ordering=-created_at`
		)
			.then((res) => (res.ok ? res.json() : { results: [] }))
			.then(({ results }) => {
				if (stale) return;
				latestComment =
					results.find((c: Record<string, any>) => c.author?.id !== page.data.user?.id) ?? null;
			})
			.catch(() => {});
		return () => (stale = true);
	});

	// Linked objects the viewer can see; the others come masked and are only counted.
	const visibleLinks = (items: any[] | undefined): any[] =>
		(items ?? []).filter((item) => !isMaskedPlaceholder(item));

	function modalMeasureCreateForm(createform: SuperForm<any>): void {
		const modalComponent: ModalComponent = {
			ref: CreateModal,
			props: {
				form: createform,
				formAction: '?/createAppliedControl',
				invalidateAll: true,
				model: data.measureModel,
				debug: false
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			title: safeTranslate('add-' + data.measureModel.localName)
		};
		modalStore.trigger(modal);
	}

	// Which task's commitment panel is open: the table stays scannable and the
	// promise is one click away.
	let expandedTask = $state<string | null>(focusTask);

	const REVIEW_STATES = [
		{ id: 'changes_requested', label: m.reviewChangesRequested(), color: '#ef4444' },
		{ id: 'resubmitted', label: m.reviewResubmitted(), color: '#f59e0b' },
		{ id: 'accepted', label: m.reviewAccepted(), color: '#10b981' }
	];
	const reviewStateMeta = (state: string | null | undefined) =>
		REVIEW_STATES.find((s) => s.id === state);

	function goToFirstFlagged() {
		tocFilterReview = 'changes_requested';
		tocSearch = '';
		const first = tocSections.find((s) => s.reviewState === 'changes_requested');
		if (first) goTo(first.index);
	}

	// A refused write (a locked round, a field the respondent may not set) would
	// otherwise re-render unflagged and read as a dead button.
	async function applied(action: string, body: unknown): Promise<boolean> {
		const result = await postAction(action, body).catch(() => null);
		if (result?.type === 'success' && result.data?.status < 400) return true;
		toastStore.trigger({
			message: m.anErrorOccurred(),
			background: 'preset-filled-error-500',
			timeout: 3000
		});
		return false;
	}

	// One at a time: the buttons sit side by side, and two verdicts in flight land in
	// whatever order the server finishes them.
	let reviewPending = $state(false);

	async function setReviewState(requirementAssessment: Record<string, any>, state: string) {
		if (reviewPending) return;
		reviewPending = true;
		try {
			const next = requirementAssessment.review_state === state ? '' : state;
			const body = { id: requirementAssessment.id, review_state: next };
			if (await applied('updateRequirementAssessment', body)) await refreshAll();
		} finally {
			reviewPending = false;
		}
	}

	function scrollToComments() {
		document.getElementById('requirement-comments')?.scrollIntoView({ behavior: 'smooth' });
	}

	const taskStatusOptions = $derived(data.taskTemplateModel?.selectOptions?.status ?? []);

	async function updateTaskStatus(taskId: string, status: string) {
		if (await applied('updateTaskTemplateStatus', { id: taskId, status })) await refreshAll();
	}

	function modalTaskTemplateCreateForm(
		createform: SuperForm<any>,
		folderContentType?: string
	): void {
		const modalComponent: ModalComponent = {
			ref: CreateModal,
			props: {
				form: createform,
				formAction: '?/createTaskTemplate',
				invalidateAll: true,
				model: data.taskTemplateModel,
				// A third-party audit lives in an enclave: offer it, else the prefilled
				// domain is not in the picker and shows blank.
				folderContentTypes: folderContentType === 'EN' ? ['DO', 'GL', 'EN'] : undefined,
				debug: false
			}
		};
		modalStore.trigger({
			type: 'component',
			component: modalComponent,
			title: m.addTaskTemplate()
		});
	}

	let createdEvidenceNames = $state<string[]>([]);
	$effect(() => {
		if (form?.newEvidence) {
			if (typeof form.newEvidence.name === 'string') {
				createdEvidenceNames = [...createdEvidenceNames, form.newEvidence.name];
			}
			form.newEvidence = undefined;
		}
	});

	function modalEvidenceCreateForm(
		requirement: { ref_id?: string | null; name?: string | null } | undefined,
		createform: SuperValidated<FormDataShape>
	): void {
		const suggestedName = suggestEvidenceName(requirement?.ref_id, requirement?.name, [
			...(data.evidenceNames ?? []),
			...createdEvidenceNames
		]);
		const modalComponent: ModalComponent = {
			ref: CreateModal,
			props: {
				form: suggestedName
					? { ...createform, data: { ...createform.data, name: suggestedName } }
					: createform,
				formAction: '?/createEvidence',
				invalidateAll: true,
				model: data.evidenceModel,
				debug: false
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			title: safeTranslate('add-' + data.evidenceModel.localName)
		};
		modalStore.trigger(modal);
	}

	function modalUpdateForm(requirementAssessment: Record<string, any>, context: string): void {
		const modalComponent: ModalComponent = {
			ref: UpdateModal,
			props: {
				form: requirementAssessment.updateForm,
				model: requirementAssessment.updatedModel,
				object: requirementAssessment.object,
				formAction: updateLinksAction(requirementAssessment.id, context),
				// Without the domain field: it is not part of what this dialog saves.
				customFolder: true,
				context
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			title: getTitle(requirementAssessment)
		};
		modalStore.trigger(modal);
	}

	// --- Score forms ---
	// Entering a score is what makes a requirement scored (as in table mode).
	function markScored(requirementAssessment: Record<string, any>) {
		if (!requirementAssessment.is_scored) {
			requirementAssessment.is_scored = true;
			update(requirementAssessment, 'is_scored');
		}
	}
	let scoreForms = $state<Record<string, any>>({});
	let docScoreForms = $state<Record<string, any>>({});

	function createScoreForms() {
		requirementAssessments.forEach((requirementAssessment, index) => {
			const id = requirementAssessment.id;
			if (!scoreForms[id]) {
				scoreForms[id] = superForm(requirementAssessment.scoreForm, {
					id: `requirement-score-${id}-${index}`
				});
			}
			if (!docScoreForms[id]) {
				docScoreForms[id] = superForm(requirementAssessment.scoreForm, {
					id: `requirement-documentation-score-${id}-${index}`
				});
			}
		});
	}
	run(createScoreForms);

	let accordionItems: Record<string, string[]> = $state(
		// svelte-ignore state_referenced_locally
		requirementAssessments.reduce(
			(acc, requirementAssessment) => {
				return {
					...acc,
					[requirementAssessment.id]:
						focusTask && requirementAssessment.id === focusRa ? ['taskTemplates'] : []
				};
			},
			{} as Record<string, string[]>
		)
	);

	// --- Title helper ---
	const titleMap = new Map();
	function getTitle(requirementAssessment: Record<string, any>) {
		if (titleMap.has(requirementAssessment.id)) {
			return titleMap.get(requirementAssessment.id);
		}
		const requirement =
			requirementHashmap[
				requirementAssessment.requirement?.id ?? requirementAssessment.requirement
			] ?? requirementAssessment;
		const result = requirement.display_short ? requirement.display_short : (requirement.name ?? '');
		titleMap.set(requirementAssessment.id, result);
		return result;
	}

	currentId = untrack(() => landing(new URL(page.url.href)));

	// --- ToC items ---
	const tocSections = $derived(
		navItems.map((item, index) => {
			if (item.type === 'splash') {
				return {
					index,
					id: item.data.id,
					title: item.data.name || 'Splash',
					result: '__splash__'
				};
			}
			if (item.type === 'section') {
				return {
					index,
					id: item.data.id,
					title: item.data.name || 'Section',
					result: '__section__'
				};
			}
			const req = item.data.requirement;
			const refId = req?.ref_id ?? '';
			const name = req?.name ?? '';
			let title = '';
			if (refId && name) {
				title = `${refId} - ${name}`;
			} else if (refId) {
				title = refId;
			} else if (name) {
				title = name;
			} else {
				title = `#${index + 1}`;
			}
			return {
				index,
				id: item.data.id,
				title,
				text: [
					title,
					req?.description,
					...Object.values<Record<string, any>>(req?.questions ?? {}).map((q) => q.text)
				].join(' '),
				result: item.data.result,
				reviewState: item.data.review_state,
				alignment: item.data.respondent_alignment,
				hasVisibleQuestions: (item.data.visible_questions ?? 0) > 0,
				owesEvidence: owesEvidence(item.data),
				units: item.data.visible_questions ?? 0,
				answered: item.data.answered_questions ?? 0,
				questionColor: getQuestionStatus(item)
			};
		})
	);

	// ToC visibility and filtering
	let tocCollapsed = $state(false);
	let tocPanelOpen = $state(false);
	function toggleToc() {
		if (window.matchMedia('(min-width: 64rem)').matches) tocCollapsed = !tocCollapsed;
		else tocPanelOpen = true;
	}
	let tocDrawer = $state<HTMLElement | null>(null);
	$effect(() => {
		if (!tocDrawer) return;
		const opener = document.activeElement as HTMLElement | null;
		tocDrawer.querySelector<HTMLElement>('input, button')?.focus();
		return () => opener?.focus();
	});
	function trapFocus(event: KeyboardEvent) {
		if (event.key !== 'Tab' || !tocDrawer) return;
		const items = [...tocDrawer.querySelectorAll<HTMLElement>('a[href], button, input')].filter(
			(item) => !item.hasAttribute('disabled')
		);
		const edge = event.shiftKey ? items[0] : items.at(-1);
		if (document.activeElement !== edge) return;
		event.preventDefault();
		(event.shiftKey ? items.at(-1) : items[0])?.focus();
	}
	let tocFilterResult = $state<string | null>(null);
	let tocFilterReview = $state<string | null>(null);
	let tocSearch = $state('');
	const resultCounts = $derived(
		result_options.map((opt) => ({
			...opt,
			count: tocSections.filter((s) => s.result === opt.id).length
		}))
	);
	// Same entries the jump walks, so the count cannot promise a missing row.
	const changesRequestedCount = $derived(
		showReviewFlags ? tocSections.filter((s) => s.reviewState === 'changes_requested').length : 0
	);

	const reviewStateCounts = $derived(
		REVIEW_STATES.map((state) => ({
			...state,
			count: tocSections.filter((s) => s.reviewState === state.id).length
		}))
	);
	const filteredTocSections = $derived(
		tocSections.filter(
			(s) =>
				(!tocFilterResult || s.result === tocFilterResult) &&
				(!tocFilterReview || !showReviewFlags || s.reviewState === tocFilterReview) &&
				normalize(s.text ?? s.title).includes(normalize(tocSearch.trim()))
		)
	);

	// Keyboard navigation
	function handleKeydown(event: KeyboardEvent) {
		if (event.key === 'Escape' && tocPanelOpen) {
			tocPanelOpen = false;
			return;
		}
		if (event.key === 'Escape' && showHistoryModal) {
			event.preventDefault();
			closeHistoryModal();
			return;
		}
		if (event.metaKey || event.ctrlKey) return;
		const focused = document.activeElement;
		// Arrow keys choose within a radio group; letters mean nothing to it.
		const isRadio = (focused as HTMLInputElement | null)?.type === 'radio';
		if (focused?.tagName !== 'BODY' && !(isRadio && !event.key.startsWith('Arrow'))) return;
		if (event.key === 'ArrowRight' || event.key === 'n') {
			event.preventDefault();
			step(1);
		}
		if (event.key === 'ArrowLeft' || event.key === 'p') {
			event.preventDefault();
			step(-1);
		}
	}

	import { page } from '$app/state';
	import { normalize } from '#lib/components/CommandPalette/commands.js';
	import CommentsPanel from '#lib/components/CommentsPanel/CommentsPanel.svelte';
	import CommitmentPanel from '#lib/components/CommitmentPanel/CommitmentPanel.svelte';
	import { onMount, tick, untrack } from 'svelte';
	// Where the sticky header parks, and how tall it is: the ToC column hangs below it.
	let stickyTop = $state(0);
	let headerHeight = $state(0);

	onMount(() => {
		document.addEventListener('keydown', handleKeydown);
		if (focusTask) {
			setTimeout(() =>
				document.getElementById(`task-${focusTask}`)?.scrollIntoView({ block: 'center' })
			);
		}
		const appbar = document.querySelector('.sticky.top-0.z-50') as HTMLElement | null;
		let cleanupAppbar: (() => void) | undefined;
		if (appbar) {
			const measure = () => (stickyTop = appbar.getBoundingClientRect().height);
			measure();
			const observer = new ResizeObserver(measure);
			observer.observe(appbar);
			window.addEventListener('resize', measure);
			cleanupAppbar = () => {
				observer.disconnect();
				window.removeEventListener('resize', measure);
			};
		}
		return () => {
			document.removeEventListener('keydown', handleKeydown);
			left = true;
			autosave.stop();
			cleanupAppbar?.();
		};
	});
</script>

<svelte:window onbeforeunload={handleBeforeUnload} />
<svelte:document onvisibilitychange={checkStatus} />

<!-- Linked objects the viewer cannot see: counted, never named. -->
{#snippet hiddenLinksNote(items: any[] | undefined)}
	{@const hidden = countMasked(items ?? [])}
	{#if hidden > 0}
		<span class="text-xs text-yellow-700" data-testid="hidden-links-note">
			{m.objectsNotVisible({ count: hidden })}
		</span>
	{/if}
{/snippet}

{#snippet toc()}
	<div class="px-2 pt-2">
		<input
			type="search"
			class="input w-full text-xs max-lg:text-sm"
			placeholder={m.searchPlaceholder()}
			aria-label={m.search()}
			bind:value={tocSearch}
			data-testid="toc-search"
		/>
	</div>
	<div class="px-2 py-2 flex flex-wrap gap-1 border-b border-surface-200-800">
		{#each resultCounts as opt}
			{#if opt.count > 0}
				<button
					class="px-2 py-1 text-[10px] rounded transition-colors flex items-center gap-1.5
								{tocFilterResult === opt.id
						? 'bg-surface-700-300 text-white font-semibold'
						: 'bg-surface-50-950 text-surface-700-300 hover:bg-surface-200-800 border border-surface-200-800'}"
					onclick={() => (tocFilterResult = tocFilterResult === opt.id ? null : opt.id)}
					title={opt.label}
				>
					<span
						class="inline-block w-1.5 h-1.5 rounded-full"
						style="background-color: {complianceResultColorMap[opt.id] ?? '#d1d5db'};"
					></span>
					{opt.count}
				</button>
			{/if}
		{/each}
		{#each reviewStateCounts as state}
			{#if state.count > 0 && showReviewFlags}
				<button
					class="px-2 py-1 text-[10px] rounded transition-colors flex items-center gap-1.5
								{tocFilterReview === state.id
						? 'bg-surface-700-300 text-white font-semibold'
						: 'bg-surface-50-950 text-surface-700-300 hover:bg-surface-200-800 border border-surface-200-800'}"
					onclick={() => (tocFilterReview = tocFilterReview === state.id ? null : state.id)}
					title={state.label}
				>
					<i class="fa-solid fa-flag text-[9px]" style="color: {state.color};"></i>
					{state.count}
				</button>
			{/if}
		{/each}
	</div>
	<nav class="p-2 space-y-0.5">
		{#if !filteredTocSections.length}
			<p class="px-2 py-1.5 text-xs text-surface-600-400" role="status">{m.noResultFound()}</p>
		{/if}
		{#each filteredTocSections as section}
			{#if section.result === '__section__'}
				<button
					class="w-full text-left px-2 py-1 text-[10px] font-bold uppercase tracking-wide text-surface-600-400 mt-2 flex items-baseline justify-between gap-2
								{section.index === currentIndex ? 'text-primary-700-300' : ''}"
					onclick={() => goTo(section.index)}
					title={section.title}
				>
					<span class="truncate">{section.title}</span>
					{#if !isAuditor && groupsById.get(section.id)}
						<span class="shrink-0 tabular-nums"
							>{groupsById.get(section.id)?.answered}/{groupsById.get(section.id)?.total}</span
						>
					{/if}
				</button>
			{:else}
				{@const item = reviewItems.get(section.id)}
				{@const done = item && !item.missing.length && !item.owesEvidence}
				{@const showCount = !isAuditor && !done && section.units > 1}
				<button
					class="w-full text-left px-2 py-1.5 max-lg:py-2.5 text-xs max-lg:text-sm rounded-md transition-colors truncate flex items-center gap-1.5
								{section.index === currentIndex
						? 'bg-primary-100-900 text-primary-800-200 font-semibold'
						: 'text-surface-600-400 hover:bg-surface-200-800'}"
					onclick={() => goTo(section.index)}
					title={section.owesEvidence
						? `${section.title} (${m.evidenceRequired()})`
						: section.title}
				>
					{#if !isAuditor && done}
						<i
							class="fa-solid fa-check w-2.5 text-success-700-300"
							role="img"
							aria-label={m.nothingRequiredMissing()}
						></i>
					{:else}
						<span
							class="inline-block w-2 h-2 rounded-full flex-shrink-0"
							style="background-color: {sectionDotColor(section)};"
						></span>
					{/if}
					<span class="truncate">{section.title}</span>
					{#if showCount}
						<span class="ml-auto shrink-0 font-normal tabular-nums"
							>{section.answered}/{section.units}</span
						>
					{/if}
					{#if showReviewFlags && reviewStateMeta(section.reviewState)}
						{@const meta = reviewStateMeta(section.reviewState)}
						<i
							class="fa-solid fa-flag text-[9px] {showCount ? '' : 'ml-auto'} flex-shrink-0"
							style="color: {meta?.color};"
							title={meta?.label}
						></i>
					{/if}
				</button>
			{/if}
		{/each}
	</nav>
{/snippet}

{#snippet saveNote(key: string)}
	{@const error = autosave.changes[key]?.error}
	<div class="flex flex-wrap items-center gap-2 text-sm text-error-700-300" aria-live="polite">
		{#if error === 'network'}
			{m.notSavedRetrying()}
		{:else if error === 'refused'}
			{m.textRefused()}
			<button
				type="button"
				class="btn btn-sm preset-tonal-surface"
				onclick={() => navigator.clipboard.writeText(String(autosave.changes[key].value))}
				>{m.copy()}</button
			>
		{:else if refusals[key]}
			{m.changeRefused()}
		{/if}
	</div>
{/snippet}

{#snippet notice(icon: string, classes: string, text: string)}
	<div class="flex items-start gap-3 rounded-md px-4 py-3 text-sm {classes}" role="status">
		<i class="fa-solid {icon} mt-0.5"></i>
		<p class="flex-1 whitespace-pre-line">{text}</p>
	</div>
{/snippet}

{#snippet receipt()}
	<section class="card border border-surface-200-800 p-5 flex gap-4" data-testid="receipt">
		<i class="fa-solid fa-circle-check text-3xl text-success-600-400"></i>
		<div class="space-y-2">
			<h2 class="text-xl font-semibold">{m.answersSubmitted()}</h2>
			{#if lastSubmission}
				<p class="text-sm text-surface-600-400">
					{submitterName
						? m.submittedByOnDate({ name: submitterName, date: submissionDate })
						: m.submittedOnDate({ date: submissionDate })}
				</p>
			{/if}
			{#if assignmentStatus === 'closed'}
				<p>{m.assignmentClosedBanner()}</p>
			{:else}
				<h3 class="font-semibold">{m.whatHappensNext()}</h3>
				<p>{m.whatHappensNextBody()}</p>
			{/if}
			<div class="flex flex-wrap gap-2 pt-2">
				<a href="/auditee-dashboard" class="btn btn-sm preset-filled-primary-500">{m.back()}</a>
				{#if complianceAssessment.attestation_ready}
					<a
						href="/compliance-assessments/{complianceAssessment.id}/export/posture-pdf?profile=attestation"
						class="btn btn-sm preset-tonal-surface"
						title={m.exportAuditAttestationDesc()}
						data-testid="respondent-export-button"
						download
					>
						<i class="fa-solid fa-file-pdf mr-2"></i>{m.exportAuditAttestation()}
					</a>
					<a
						href="/compliance-assessments/{complianceAssessment.id}/export/submission-archive"
						class="btn btn-sm preset-tonal-surface"
						title={m.downloadSubmissionDesc()}
						data-testid="submission-archive-button"
						download
					>
						<i class="fa-solid fa-file-zipper mr-2"></i>{m.downloadSubmission()}
					</a>
				{/if}
			</div>
		</div>
	</section>
{/snippet}

<div class="flex flex-col sm:p-4">
	<div
		class="card px-3 sm:px-6 py-4 bg-surface-50-950 flex flex-col shadow-lg w-full h-full space-y-3"
	>
		<!-- Header, as in table-mode: navigation and actions above, ToC and progress below. -->
		<div
			class="sticky z-20 -mx-3 sm:-mx-6 flex flex-col gap-2 border-b border-surface-200-800 bg-surface-50-950/95 px-3 sm:px-6 py-2.5 backdrop-blur"
			style="top: {stickyTop}px"
			bind:clientHeight={headerHeight}
		>
			<div class="flex flex-wrap items-center gap-x-4 gap-y-2">
				<div class="flex items-center gap-3 min-w-0">
					<a
						href={backHref}
						class="flex items-center gap-2 shrink-0 text-primary-800-200 hover:text-primary-600-400"
						data-testid="back-button"
					>
						<i class="fa-solid fa-arrow-left"></i>{m.back()}
					</a>
					{#if complianceAssessment.framework?.name}
						<span
							class="hidden lg:block text-sm text-surface-600-400 truncate min-w-0 max-w-64"
							title={complianceAssessment.framework.name}
						>
							<i class="fa-solid fa-book mr-1"></i>{complianceAssessment.framework.name}
						</span>
					{/if}
					{#if assignmentStatusTag && flagsInTag && changesRequestedCount > 0}
						<button
							type="button"
							class="badge text-xs shrink-0 cursor-pointer {assignmentStatusTag.classes}"
							onclick={goToFirstFlagged}
							title="{assignmentStatusTag.description} {m.itemsNeedingChanges({
								count: changesRequestedCount
							})}"
							data-testid="assignment-status-tag"
						>
							<i class="fa-solid {assignmentStatusTag.icon} mr-1"></i>{assignmentStatusTag.label}
							<span class="ml-2 inline-flex items-center" data-testid="flagged-items-counter">
								<i class="fa-solid fa-flag mr-1"></i>{changesRequestedCount}
							</span>
						</button>
					{:else if assignmentStatusTag}
						<span
							class="badge text-xs shrink-0 {assignmentStatusTag.classes}"
							title={assignmentStatusTag.description}
							data-testid="assignment-status-tag"
						>
							<i class="fa-solid {assignmentStatusTag.icon} mr-1"></i>{assignmentStatusTag.label}
						</span>
					{/if}
					{#if changesRequestedCount > 0 && !flagsInTag}
						<button
							type="button"
							class="badge text-xs shrink-0 preset-tonal-error cursor-pointer"
							onclick={goToFirstFlagged}
							title={m.itemsNeedingChanges({ count: changesRequestedCount })}
							data-testid="flagged-items-counter"
						>
							<i class="fa-solid fa-flag mr-1"></i>{changesRequestedCount}
						</button>
					{/if}
				</div>
				<div class="flex items-center gap-3 shrink-0 ml-auto">
					<span
						class="text-sm whitespace-nowrap {autosave.failed.length
							? 'font-semibold text-error-700-300'
							: 'text-surface-600-400'}"
						role="status"
						data-testid="save-status"
					>
						{#if autosave.failed.length}
							<i class="fa-solid fa-triangle-exclamation mr-1"></i>{m.notSaved()}
						{:else if autosave.unsaved}
							<i class="fa-solid fa-spinner fa-spin mr-1"></i>{m.saving()}
						{:else if autosave.savedAt}
							<i class="fa-solid fa-check mr-1"></i>{m.savedAtTime({
								time: autosave.savedAt.toLocaleTimeString(getLocale(), {
									hour: '2-digit',
									minute: '2-digit'
								})
							})}
						{:else if canSubmit}
							<span class="hidden sm:inline">{m.savesAutomatically()}</span>
						{/if}
					</span>
					{#if !isAuditor && assignment?.events?.length > 0}
						<button
							type="button"
							class="btn btn-sm preset-tonal-surface whitespace-nowrap"
							onclick={openHistoryModal}
							title={m.viewHistory()}
							aria-label={m.eventsHistory()}
							data-testid="events-history-button"
						>
							<i class="fa-solid fa-clock-rotate-left"></i>
							<span class="ml-2 hidden lg:inline">{m.eventsHistory()}</span>
							<span class="ml-1 text-xs text-surface-500">{assignment.events.length}</span>
						</button>
					{/if}
					{#if canReview}
						<button
							class="btn btn-sm preset-tonal-error whitespace-nowrap"
							onclick={handleRequestChanges}
							disabled={isSubmitting}
							data-testid="request-changes-button"
						>
							<i class="fa-solid fa-rotate-left mr-2"></i>{m.requestChanges()}
						</button>
						<button
							class="btn btn-sm preset-filled-success-500 whitespace-nowrap"
							onclick={handleCloseAssignment}
							disabled={isSubmitting}
							data-testid="close-assignment-button"
						>
							{#if isSubmitting}
								<i class="fa-solid fa-spinner fa-spin mr-2"></i>
							{:else}
								<i class="fa-solid fa-check mr-2"></i>
							{/if}
							{m.closeAssignment()}
						</button>
					{/if}
					{#if !isAuditor && !reviewing}
						<button
							type="button"
							class="btn btn-sm whitespace-nowrap {canSubmit
								? 'preset-filled-primary-500'
								: 'preset-tonal-surface'}"
							onclick={() => open(REVIEW)}
							data-testid="submit-for-review-button"
						>
							{canSubmit ? m.reviewAndSubmit() : m.viewSummary()}
						</button>
					{/if}
				</div>
			</div>
			<div class="flex items-center gap-4 flex-wrap border-t border-surface-100-900 pt-2">
				<button
					type="button"
					class="btn btn-sm shrink-0 border font-medium preset-tonal-surface border-surface-300-700 {reviewing
						? 'lg:hidden'
						: ''}"
					onclick={toggleToc}
				>
					<i class="fa-solid {tocCollapsed ? 'fa-list-ul' : 'fa-angles-left'} mr-2"></i>
					{m.tableOfContents()}
				</button>
				{#if complianceAssessment.eta || complianceAssessment.due_date}
					<div class="hidden sm:flex items-center space-x-4 text-sm text-surface-600-400 shrink-0">
						{#if complianceAssessment.eta}
							<span
								><i class="fa-solid fa-calendar mr-1"></i>{m.eta()}: {formatDate(
									new Date(`${complianceAssessment.eta}T00:00`),
									false,
									getLocale()
								)}</span
							>
						{/if}
						{#if complianceAssessment.due_date}
							<span
								><i class="fa-solid fa-calendar-check mr-1"></i>{m.dueDate()}: {formatDate(
									new Date(`${complianceAssessment.due_date}T00:00`),
									false,
									getLocale()
								)}</span
							>
						{/if}
					</div>
				{/if}
				<div class="flex flex-1 items-center space-x-3 min-w-[120px] sm:min-w-[240px]">
					<div class="flex-1 bg-surface-200-800 rounded-full h-2">
						<div
							class="h-2 rounded-full transition-all duration-500 ease-out"
							style="width: {progressPercent}%; background: linear-gradient(90deg, var(--color-primary-500), var(--color-primary-400));"
						></div>
					</div>
					<span class="text-sm font-medium text-surface-600-400 whitespace-nowrap">
						{#if useQuestionProgress}
							{answeredQuestions}/{totalQuestions}
							<span class="hidden sm:inline">{m.questions()} ({progressPercent}%)</span>
						{:else}
							{assessedCount}/{totalAssessable} ({progressPercent}%)
						{/if}
					</span>
				</div>
				{#if canSubmit}
					{#if missingCount || owedCount}
						<button
							type="button"
							class="btn btn-sm preset-tonal-warning border border-warning-500 font-semibold max-sm:w-full max-sm:justify-between whitespace-normal text-left"
							onclick={goToNextMissing}
							data-testid="left-to-do"
						>
							{leftLabel}<i class="fa-solid fa-arrow-right ml-2"></i>
						</button>
					{:else}
						<span class="text-sm font-semibold text-success-700-300" data-testid="left-to-do">
							<i class="fa-solid fa-check mr-1"></i>{m.nothingRequiredMissing()}
						</span>
					{/if}
				{/if}
			</div>
		</div>

		{#if autosave.failed.length && !lockedMeanwhile}
			<div
				class="flex flex-wrap items-center gap-3 rounded-md preset-tonal-error px-4 py-3 text-sm"
				data-testid="unsaved-banner"
			>
				<p class="flex-1">
					<strong>{m.changesNotSaved({ count: autosave.failed.length })}</strong>
					{#if signedOut}
						{m.signInAgainToSave()}
					{:else if autosave.failed.some((change) => change.error === 'network')}
						{m.keepPageOpen()}
					{/if}
				</p>
				<button
					type="button"
					class="btn btn-sm preset-filled-error-500"
					onclick={() => autosave.retry()}>{m.retry()}</button
				>
			</div>
		{/if}
		{#if lockedMeanwhile}
			{@render notice(
				'fa-lock',
				'preset-tonal-warning',
				assignmentStatus === 'submitted' && submitterName
					? m.roundSubmittedMeanwhile({ name: submitterName, date: submissionDate })
					: m.roundLockedMeanwhile()
			)}
		{/if}
		{#if reviewerObservation}
			<div data-testid="reviewer-observation-strip">
				{@render notice(
					'fa-comment-dots',
					'preset-tonal-error',
					`${m.reviewerObservation()}: ${reviewerObservation}`
				)}
			</div>
		{/if}

		<!-- Read-only banner (only for CA-level locks, not assignment-level) -->
		{#if complianceAssessment.is_locked || complianceAssessment.status === 'in_review'}
			<div
				class="bg-surface-50-950 border border-yellow-200 border-l-[3px] border-l-yellow-500 rounded-lg px-5 py-3 flex items-center gap-3 shadow-sm"
			>
				<div
					class="w-8 h-8 rounded-full bg-yellow-50 flex items-center justify-center flex-shrink-0"
				>
					<i class="fa-solid fa-lock text-yellow-500 text-sm"></i>
				</div>
				<p class="text-sm text-yellow-800 font-medium">
					{complianceAssessment.is_locked
						? m.lockedAssessmentMessage()
						: m.assessmentInReviewMessage()}
				</p>
			</div>
		{/if}
		<div class="flex flex-row items-start gap-4">
			{#if !tocCollapsed && !reviewing}
				<!-- Table of contents column (child of the card, toggled from the header) -->
				<div
					class="hidden lg:block w-72 flex-shrink-0 self-start sticky overflow-y-auto border-r border-surface-200-800 pr-2"
					style="top: {stickyTop + headerHeight}px; max-height: calc(100vh - {stickyTop +
						headerHeight}px - 1rem)"
				>
					{@render toc()}
				</div>
			{/if}
			<div class="flex-1 min-w-0 flex flex-col space-y-4">
				<!-- Current item: review, splash screen or requirement assessment -->
				{#if reviewing}
					<ReviewView
						groups={reviewGroups}
						readOnly={!canSubmit}
						unsaved={Object.keys(autosave.changes).length || Number(reloading)}
						submitting={isSubmitting}
						onOpen={open}
						onSubmit={submitForReview}
						receipt={['submitted', 'closed'].includes(assignmentStatus) ? receipt : undefined}
					/>
				{:else if currentSplashNode}
					<SplashCard
						name={currentSplashNode.name}
						description={currentSplashNode.description}
						id="current-requirement"
						class="card bg-surface-50-950 shadow-md"
					/>
				{:else if currentSectionNode}
					<div
						id="current-requirement"
						class="card bg-surface-100-900 shadow-sm border-l-4 border-l-gray-400 px-6 py-3"
					>
						<h3 class="text-lg font-semibold text-surface-700-300">{currentSectionNode.name}</h3>
						{#if currentSectionNode.description}
							<div class="mt-2">
								<MarkdownRenderer content={currentSectionNode.description} />
							</div>
						{/if}
					</div>
				{:else if currentItem}
					{@const requirementAssessment = currentItem}
					{@const requirement =
						requirementHashmap[
							requirementAssessment.requirement?.id ?? requirementAssessment.requirement
						] ?? requirementAssessment}
					<div
						id="current-requirement"
						class="card bg-surface-50-950 shadow-md border-t-[3px] border-t-orange-400 px-4 sm:px-6 py-5 flex flex-col space-y-4"
					>
						<!-- Requirement title -->
						<div class="flex flex-wrap items-start justify-between gap-4">
							<div>
								<h3 class="text-xl font-semibold text-orange-600">
									{getTitle(requirementAssessment)}
								</h3>
							</div>
							{#if isAuditor}
								<div class="flex items-center gap-1 flex-shrink-0">
									<button
										type="button"
										class="btn btn-sm {requirementAssessment.review_state === 'changes_requested'
											? 'preset-filled-error-500'
											: 'preset-tonal-surface'}"
										onclick={() => setReviewState(requirementAssessment, 'changes_requested')}
										disabled={reviewPending}
										title={requirementAssessment.review_state === 'changes_requested'
											? m.removeChangeRequestFlag()
											: m.flagForChangeRequest()}
									>
										<i class="fa-solid fa-flag mr-1"></i>{requirementAssessment.review_state ===
										'changes_requested'
											? m.removeChangeRequestFlag()
											: m.flagForChangeRequest()}
									</button>
									<button
										type="button"
										class="btn btn-sm {requirementAssessment.review_state === 'accepted'
											? 'preset-filled-success-500'
											: 'preset-tonal-surface'}"
										onclick={() => setReviewState(requirementAssessment, 'accepted')}
										disabled={reviewPending}
										aria-label={m.markAsAccepted()}
										aria-pressed={requirementAssessment.review_state === 'accepted'}
										title={m.markAsAccepted()}
									>
										<i class="fa-solid fa-check"></i>
									</button>
								</div>
							{:else if showReviewFlags && reviewStateMeta(requirementAssessment.review_state)}
								{@const meta = reviewStateMeta(requirementAssessment.review_state)}
								<span
									class="badge text-xs flex-shrink-0"
									style="background-color: {meta?.color}1a; color: {meta?.color};"
								>
									<i class="fa-solid fa-flag mr-1"></i>{meta?.label}
								</span>
							{/if}
						</div>
						{#if showReviewFlags && !isAuditor && requirementAssessment.review_state === 'changes_requested'}
							<div
								class="bg-surface-100-900 rounded-md px-4 py-2 flex max-sm:flex-col sm:items-center justify-between gap-3 text-sm text-surface-700-300"
							>
								<div class="min-w-0">
									<p>
										<i class="fa-solid fa-flag text-red-500 mr-2"></i>{m.changesRequestedItemHint()}
									</p>
									{#if latestComment}
										<p class="mt-1 whitespace-pre-line break-words" data-testid="latest-comment">
											{#if formatEventActor(latestComment.author, '')}<strong
													>{formatEventActor(latestComment.author)}:</strong
												>{/if}
											{latestComment.body}
										</p>
									{/if}
								</div>
								{#if page.data?.featureflags?.comments && showComments}
									<button
										type="button"
										class="btn btn-sm preset-tonal-error"
										onclick={scrollToComments}
									>
										{m.seeComments()}
									</button>
								{/if}
							</div>
						{/if}

						<!-- Description -->
						{#if requirement.description}
							<div class="card w-full p-4 preset-tonal-primary">
								{#key requirement.id}
									<ShowMore><MarkdownRenderer content={requirement.description} /></ShowMore>
								{/key}
							</div>
						{/if}

						<!-- Additional info (annotation, typical evidence) -->
						{#if requirement.annotation || requirement.typical_evidence}
							<div class="card p-4 preset-tonal-secondary text-sm flex flex-col space-y-2 w-full">
								<h4 class="font-semibold text-base">
									<i class="fa-solid fa-circle-info mr-2"></i>{m.additionalInformation()}
								</h4>
								{#key requirement.id}
									<ShowMore>
										{#if requirement.annotation}
											<div>
												<p class="font-medium">
													<i class="fa-solid fa-pencil mr-1"></i>{m.annotation()}
												</p>
												<MarkdownRenderer content={requirement.annotation} />
											</div>
										{/if}
										{#if requirement.typical_evidence}
											<div>
												<p class="font-medium">
													<i class="fa-solid fa-pencil mr-1"></i>{m.typicalEvidence()}
												</p>
												<MarkdownRenderer content={requirement.typical_evidence} />
											</div>
										{/if}
									</ShowMore>
								{/key}
							</div>
						{/if}

						<!-- Assessment form -->
						{#if requirementAssessment.assessable}
							{#key requirementAssessment.id}
								<form
									class="flex flex-col space-y-4 items-center justify-evenly w-full"
									id="tableModeForm-{requirementAssessment.id}"
									action="?/updateRequirementAssessment"
									method="post"
								>
									<!-- Questions (if present) -->
									{#if showAnswers && requirement.questions != null && Object.keys(requirement.questions).length !== 0}
										<div class="flex flex-col w-full space-y-2">
											<Question
												bind:this={questionForm}
												questions={requirement.questions}
												initialValue={answersOf(requirementAssessment)}
												field="answers"
												plain
												disabled={!canEditAnswers}
												onChange={(urn, newAnswer) =>
													updateAnswer(requirementAssessment, urn, newAnswer)}
											>
												{#snippet note(urn)}
													{@render saveNote(
														changeKey({ id: requirementAssessment.id, field: 'answers', urn })
													)}
												{/snippet}
											</Question>
										</div>
									{/if}

									<!-- Auto-alignment question (when no framework questions) -->
									{#if shouldShowAutoQuestion(requirement, viewerRole, complianceAssessment)}
										<div class="flex flex-col w-full space-y-2">
											<Question
												bind:this={alignmentForm}
												plain
												questions={buildAutoAlignmentQuestion({
													text: m.areYouAlignedWithThisRequirement(),
													yes: m.yes(),
													no: m.no(),
													inProgress: m.inProgress(),
													notApplicable: m.notApplicable()
												})}
												initialValue={{
													[AUTO_ALIGNMENT_QUESTION_URN]: choiceUrnFromAlignmentValue(
														requirementAssessment.respondent_alignment
													)
												}}
												field="respondent_alignment"
												disabled={!canEditAlignment}
												onChange={(_urn, choiceUrn) => {
													const newAlignment = alignmentValueFromChoiceUrn(choiceUrn);
													requirementAssessment.respondent_alignment = newAlignment;
													update(requirementAssessment, 'respondent_alignment');
												}}
											>
												{#snippet note()}
													{@render saveNote(
														changeKey({
															id: requirementAssessment.id,
															field: 'respondent_alignment'
														})
													)}
												{/snippet}
											</Question>
										</div>
									{/if}

									<!-- Auditor badge: respondent's alignment answer -->
									{#if viewerRole === 'auditor' && showRespondentAlignment && requirementAssessment.respondent_alignment}
										<div class="flex flex-col items-center my-2">
											<p class="text-xs italic text-surface-600">
												{m.respondentAnswered()}
											</p>
											<span
												class="badge text-sm font-semibold text-white"
												style="background-color: {alignmentColorMap[
													requirementAssessment.respondent_alignment
												]}"
											>
												{safeTranslate(requirementAssessment.respondent_alignment)}
											</span>
										</div>
									{/if}

									{#key fieldResets}
										<!-- Status -->
										{#if showStatus}
											<div class="flex flex-col items-center w-full my-2">
												<p class="flex items-center font-semibold text-purple-600 italic">
													{m.status()}
												</p>
												<RadioGroup
													possibleOptions={status_options}
													key="id"
													labelKey="label"
													field="status"
													ariaLabel={m.status()}
													disabled={!canEditStatus}
													initialValue={requirementAssessment.status ?? 'to_do'}
													onChange={(newValue) => {
														requirementAssessment.status = newValue;
														update(requirementAssessment, 'status');
													}}
												/>
											</div>
										{/if}

										<!-- Result -->
										{#if showResult}
											<div
												class="flex flex-col items-center w-full my-2"
												data-testid="result-field"
											>
												<p class="flex items-center font-semibold text-purple-600 italic">
													{m.result()}
												</p>
												{#if hasComputedResult(requirement.questions)}
													<span
														class="badge text-sm font-semibold"
														style={resultBadgeStyle(requirementAssessment.result)}
													>
														{safeTranslate(requirementAssessment.result)}
													</span>
												{:else}
													<RadioGroup
														possibleOptions={requirementResultOptions(
															page.data.settings?.disable_partially_compliant_result,
															requirementAssessment.result
														)}
														key="id"
														labelKey="label"
														field="result"
														ariaLabel={m.result()}
														colorMap={complianceResultTailwindColorMap}
														disabled={!canEditResult}
														initialValue={requirementAssessment.result}
														onChange={(newValue) => {
															const newResult =
																requirementAssessment.result === newValue
																	? 'not_assessed'
																	: newValue;
															requirementAssessment.result = newResult;
															update(requirementAssessment, 'result');
														}}
													/>
												{/if}
											</div>
										{/if}

										<!-- Applicability (score-only audits) -->
										{#if applicabilityToggle}
											<div class="flex justify-center w-full my-2">
												<ApplicabilityToggle
													applicable={!isNotApplicable(requirementAssessment)}
													disabled={!canEditScore}
													onChange={(result) => setApplicability(requirementAssessment, result)}
												/>
											</div>
										{/if}

										<!-- Extended result -->
										{#if showExtendedResult}
											<div class="flex flex-col items-center w-full my-2">
												<p class="flex items-center font-semibold text-purple-600 italic">
													{m.extendedResult()}
												</p>
												<RadioGroup
													possibleOptions={extended_result_options}
													key="id"
													labelKey="label"
													field="extended_result"
													ariaLabel={m.extendedResult()}
													disabled={!canEditExtendedResult}
													initialValue={requirementAssessment.extended_result ?? null}
													onChange={(newValue) => {
														const next =
															requirementAssessment.extended_result === newValue ? null : newValue;
														requirementAssessment.extended_result = next;
														update(requirementAssessment, 'extended_result');
													}}
												/>
											</div>
										{/if}

										<!-- Score -->
										{#if showScore}
											<div class="flex flex-col w-full place-items-center">
												{#if complianceAssessment.scoring_enabled && isNotApplicable(requirementAssessment)}
													<!-- Not applicable, computed score or not: what it counts for, greyed. -->
													<NotApplicableScores
														value={requirementAssessment.anchored_score}
														min={requirementAssessment.effective_min_score ??
															complianceAssessment.min_score}
														max={requirementAssessment.effective_max_score ??
															complianceAssessment.max_score}
														scoresDefinition={requirementAssessment.effective_scores_definition ??
															complianceAssessment.scores_definition}
														showImplementation
														showDocumentation={showDocumentationScore}
														implementationLabel={complianceAssessment.show_documentation_score
															? m.implementationScore()
															: m.score()}
													/>
												{:else if complianceAssessment.scoring_enabled && hasComputedScore(requirement.questions)}
													{@const raMin =
														requirementAssessment.effective_min_score ??
														complianceAssessment.min_score}
													{@const raMax =
														requirementAssessment.effective_max_score ??
														complianceAssessment.max_score}
													<div class="flex flex-row items-center space-x-4">
														<span class="font-medium">{m.score()}</span>
														<div class="shrink-0 relative">
															<Progress
																value={formatScoreValue(
																	requirementAssessment.score,
																	raMax,
																	false,
																	raMin
																)}
																min={0}
																max={100}
															>
																<Progress.Circle class="[--size:--spacing(10)]">
																	<Progress.CircleTrack />
																	<Progress.CircleRange
																		class={displayScoreColor(
																			requirementAssessment.score,
																			raMax,
																			false,
																			raMin
																		)}
																	/>
																</Progress.Circle>
																<div class="absolute inset-0 flex items-center justify-center">
																	<span class="text-xs font-bold"
																		>{requirementAssessment.score}</span
																	>
																</div>
															</Progress>
														</div>
													</div>
												{:else if complianceAssessment.scoring_enabled}
													{@const raMin =
														requirementAssessment.effective_min_score ??
														complianceAssessment.min_score}
													{@const raMax =
														requirementAssessment.effective_max_score ??
														complianceAssessment.max_score}
													{@const raScoresDef =
														requirementAssessment.effective_scores_definition ??
														complianceAssessment.scores_definition}
													<ScorePair>
														{#snippet implementation()}
															<Score
																form={scoreForms[requirementAssessment.id]}
																min_score={raMin}
																max_score={raMax}
																scores_definition={raScoresDef}
																field="score"
																label={complianceAssessment.show_documentation_score
																	? m.implementationScore()
																	: m.score()}
																styles="w-full p-1"
																onChange={(newScore) => {
																	requirementAssessment.score = newScore;
																	markScored(requirementAssessment);
																	update(requirementAssessment, 'score', { delay: 500 });
																}}
																disabled={!canEditScore}
															/>
														{/snippet}
														{#snippet documentation()}
															{#if showDocumentationScore}
																<Score
																	form={docScoreForms[requirementAssessment.id]}
																	min_score={raMin}
																	max_score={raMax}
																	scores_definition={raScoresDef}
																	field="documentation_score"
																	label={m.documentationScore()}
																	isDoc={true}
																	styles="w-full p-1"
																	onChange={(newScore) => {
																		requirementAssessment.documentation_score = newScore;
																		markScored(requirementAssessment);
																		update(requirementAssessment, 'documentation_score', {
																			delay: 500
																		});
																	}}
																	disabled={!canEditDocumentationScore}
																/>
															{/if}
														{/snippet}
													</ScorePair>
													{#if showDocumentationScore && requirementAssessment.is_scored && requirementAssessment.score != null}
														<ScoreControl
															editable={false}
															value={roundScore(
																maturityScore(
																	requirementAssessment.score,
																	requirementAssessment.documentation_score,
																	raMin
																)
															)}
															min={raMin}
															max={raMax}
															label={m.maturity()}
														/>
													{/if}
												{/if}
											</div>
										{/if}
									{/key}

									{#if showEvidences}
										<section
											id="requirement-evidence"
											class="w-full space-y-2 rounded-xl border border-surface-200-800 px-4 py-3"
										>
											<h4 class="flex flex-wrap items-center gap-2 font-semibold">
												{m.evidence()}
												<span class="badge preset-tonal-primary" data-testid="evidence-count"
													>{requirementAssessment.evidences?.length ?? 0}</span
												>
												{#if requirement.evidence_required}
													<span
														class="badge {owesEvidence(requirementAssessment)
															? 'preset-tonal-error'
															: 'preset-tonal-success'}"
														data-testid="evidence-required-badge"
													>
														{owesEvidence(requirementAssessment)
															? m.evidenceRequired()
															: m.evidenceProvided()}
													</span>
												{/if}
											</h4>
											{#if canEditEvidences}
												<div class="flex flex-wrap gap-2 items-center">
													<button
														class="btn preset-filled-primary-500 self-start"
														onclick={() =>
															modalEvidenceCreateForm(
																requirementAssessment.requirement,
																requirementAssessment.evidenceCreateForm
															)}
														type="button"
														data-testid="create-evidence-button"
													>
														<i class="fa-solid fa-plus mr-2"></i>{m.addEvidence()}
													</button>
													<button
														class="btn preset-filled-secondary-500 self-start"
														type="button"
														data-testid="select-evidence-button"
														onclick={() =>
															modalUpdateForm(requirementAssessment, 'selectEvidences')}
													>
														<i class="fa-solid fa-hand-pointer mr-2"></i>{m.selectEvidence()}
													</button>
												</div>
											{/if}
											<div class="flex flex-wrap space-x-2 items-center">
												{#each visibleLinks(requirementAssessment.evidences) as evidence}
													<p class="p-2">
														<Anchor
															class="anchor"
															href="/evidences/{evidence.id}"
															label={evidence.str}
															data-testid="evidence-link"
														>
															<i class="fa-solid fa-file-lines mr-2"></i>{evidence.str}
														</Anchor>
													</p>
												{/each}
												{@render hiddenLinksNote(requirementAssessment.evidences)}
											</div>
										</section>
									{/if}

									{#if showObservation}
										<div class="flex flex-col w-full space-y-1 pt-2">
											<label class="font-semibold" for="observation-{requirementAssessment.id}"
												>{m.observation()}</label
											>
											<ObservationField
												id="observation-{requirementAssessment.id}"
												value={unsavedValue(requirementAssessment, 'observation')}
												placeholder={isAuditor ? '' : m.observationForReviewer()}
												disabled={!canEditObservation}
												onSave={(newValue) => {
													requirementAssessment.observation = newValue;
													update(requirementAssessment, 'observation', { keep: true });
												}}
											/>
											{@render saveNote(
												changeKey({ id: requirementAssessment.id, field: 'observation' })
											)}
										</div>
									{/if}

									<Accordion
										multiple
										value={accordionItems[requirementAssessment.id]}
										onValueChange={(e) => (accordionItems[requirementAssessment.id] = e.value)}
									>
										<!-- Applied Controls -->
										{#if showAppliedControls}
											<Accordion.Item value="appliedControl">
												<Accordion.ItemTrigger class="flex w-full items-center cursor-pointer">
													<p class="flex flex-1 items-center space-x-2 text-left">
														<span>{m.appliedControl()}</span>
														{#if requirementAssessment.applied_controls != null}
															<span class="badge preset-tonal-primary"
																>{requirementAssessment.applied_controls.length}</span
															>
														{/if}
													</p>

													<Accordion.ItemIndicator
														class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90"
														><svg
															xmlns="http://www.w3.org/2000/svg"
															width="14px"
															height="14px"
															viewBox="0 0 448 512"
															><path
																d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
															/></svg
														></Accordion.ItemIndicator
													>
												</Accordion.ItemTrigger>
												<Accordion.ItemContent>
													{#if canEditAppliedControls}
														<div class="flex flex-row space-x-2 items-center">
															<button
																class="btn preset-filled-primary-500 self-start"
																onclick={() =>
																	modalMeasureCreateForm(requirementAssessment.measureCreateForm)}
																type="button"
															>
																<i class="fa-solid fa-plus mr-2"></i>{m.addAppliedControl()}
															</button>
															<button
																class="btn preset-filled-secondary-500 self-start"
																type="button"
																onclick={() =>
																	modalUpdateForm(requirementAssessment, 'selectAppliedControls')}
															>
																<i class="fa-solid fa-hand-pointer mr-2"
																></i>{m.selectAppliedControls()}
															</button>
														</div>
													{/if}
													<div class="flex flex-wrap space-x-2 items-center">
														{#each visibleLinks(requirementAssessment.applied_controls) as ac}
															<p class="p-2">
																<Anchor
																	class="anchor"
																	href="/applied-controls/{ac.id}"
																	label={ac.str}
																>
																	<i class="fa-solid fa-fire-extinguisher mr-2"></i>{ac.str}
																</Anchor>
															</p>
														{/each}
														{@render hiddenLinksNote(requirementAssessment.applied_controls)}
													</div>
												</Accordion.ItemContent>
											</Accordion.Item>
										{/if}

										<!-- Tasks -->
										{#if showTaskTemplates}
											<Accordion.Item value="taskTemplates">
												<Accordion.ItemTrigger
													class="flex w-full items-center cursor-pointer"
													data-testid="task-templates-accordion-trigger"
												>
													<p class="flex flex-1 items-center space-x-2 text-left">
														<span>{m.taskTemplates()}</span>
														{#if requirementAssessment.task_templates != null}
															<span class="badge preset-tonal-primary"
																>{requirementAssessment.task_templates.length}</span
															>
														{/if}
													</p>

													<Accordion.ItemIndicator
														class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90"
														><svg
															xmlns="http://www.w3.org/2000/svg"
															width="14px"
															height="14px"
															viewBox="0 0 448 512"
															><path
																d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
															/></svg
														></Accordion.ItemIndicator
													>
												</Accordion.ItemTrigger>
												<Accordion.ItemContent>
													{#if canEditTaskTemplates}
														<div class="flex flex-row space-x-2 items-center mb-2">
															<button
																class="btn preset-filled-primary-500 self-start"
																type="button"
																data-testid="add-task-template-button"
																onclick={() =>
																	modalTaskTemplateCreateForm(
																		requirementAssessment.taskTemplateCreateForm,
																		requirementAssessment.folder?.content_type
																	)}
															>
																<i class="fa-solid fa-plus mr-2"></i>{m.addTaskTemplate()}
															</button>
															<button
																class="btn preset-filled-secondary-500 self-start"
																type="button"
																onclick={() =>
																	modalUpdateForm(requirementAssessment, 'selectTaskTemplates')}
															>
																<i class="fa-solid fa-hand-pointer mr-2"></i>{m.taskTemplates()}
															</button>
														</div>
													{/if}
													{#if !requirementAssessment.task_templates?.length}
														<p class="text-sm text-surface-600-400 p-2">{m.noTaskTemplates()}</p>
													{:else}
														<table class="w-full text-sm">
															<thead class="text-surface-600-400 border-b border-surface-200-800">
																<tr>
																	<th class="text-left font-medium py-1">{m.name()}</th>
																	<th class="text-left font-medium py-1">{m.eta()}</th>
																	<th class="text-left font-medium py-1">{m.status()}</th>
																	{#if showCommitment}
																		<th class="text-left font-medium py-1">{m.commitment()}</th>
																		<th class="w-8"></th>
																	{/if}
																</tr>
															</thead>
															<tbody>
																{#each visibleLinks(requirementAssessment.task_templates) as task}
																	<tr
																		id="task-{task.id}"
																		class="border-b border-surface-100-900"
																		class:bg-primary-100-900={task.id === focusTask}
																	>
																		<td class="py-2">
																			<i class="fa-solid fa-list-check mr-2 text-surface-500"
																			></i>{task.str}
																		</td>
																		<td class="py-2">{task.task_date ?? '--'}</td>
																		<td class="py-2">
																			{#if task.status && canEditTaskTemplates}
																				<select
																					class="select select-sm text-xs w-36"
																					aria-label={m.status()}
																					value={task.status}
																					onchange={(e) =>
																						updateTaskStatus(task.id, e.currentTarget.value)}
																				>
																					{#each taskStatusOptions as option}
																						<option value={option.value}
																							>{safeTranslate(option.label)}</option
																						>
																					{/each}
																				</select>
																			{:else}
																				{task.status ? safeTranslate(task.status) : '--'}
																			{/if}
																		</td>
																		{#if showCommitment}
																			<td class="py-2">
																				{task.commitment_state && task.commitment_state !== '--'
																					? safeTranslate(task.commitment_state)
																					: '--'}
																				{#if task.committed_eta}
																					<span class="text-xs text-surface-600-400"
																						>({task.committed_eta})</span
																					>
																				{/if}
																			</td>
																			<td class="py-2 text-right">
																				<button
																					type="button"
																					class="btn-icon btn-icon-sm preset-tonal-surface"
																					aria-label={m.commitment()}
																					onclick={() =>
																						(expandedTask =
																							expandedTask === task.id ? null : task.id)}
																				>
																					<i
																						class="fa-solid {expandedTask === task.id
																							? 'fa-chevron-up'
																							: 'fa-chevron-down'}"
																					></i>
																				</button>
																			</td>
																		{/if}
																	</tr>
																	{#if showCommitment && expandedTask === task.id}
																		<tr>
																			<td colspan="5" class="pb-3">
																				<CommitmentPanel urlModel="task-templates" object={task} />
																			</td>
																		</tr>
																	{/if}
																{/each}
															</tbody>
														</table>
														{@render hiddenLinksNote(requirementAssessment.task_templates)}
													{/if}
												</Accordion.ItemContent>
											</Accordion.Item>
										{/if}
									</Accordion>
								</form>
							{/key}
						{/if}
						{#if page.data?.featureflags?.comments && showComments}
							<div id="requirement-comments">
								<CommentsPanel
									parentType="requirement_assessment"
									parentId={requirementAssessment.id}
								/>
							</div>
						{/if}
					</div>
				{/if}

				<!-- Previous / Next navigation (shown for both splash and assessment items) -->
				{#if currentNavItem}
					<div class="flex items-center justify-between card bg-surface-50-950 shadow-sm px-5 py-3">
						<button
							class="btn preset-tonal-surface"
							disabled={prevStop === undefined}
							onclick={() => step(-1)}
						>
							<i class="fa-solid fa-arrow-left mr-2"></i>
							{m.previous()}
						</button>
						<span class="text-sm text-surface-600-400">
							{stops.filter((i) => i <= currentIndex).length} / {stops.length}
						</span>
						<button
							class="btn preset-filled-primary-500"
							disabled={nextStop === undefined && isAuditor}
							onclick={() => step(1)}
						>
							{nextStop === undefined && !isAuditor ? m.review() : m.next()}
							<i class="fa-solid fa-arrow-right ml-2"></i>
						</button>
					</div>
				{:else if !reviewing}
					<div class="flex flex-col items-center justify-center py-20">
						<div
							class="w-16 h-16 rounded-2xl bg-surface-200-800 flex items-center justify-center mb-5"
						>
							<i class="fa-solid fa-clipboard-check text-2xl text-surface-300-700"></i>
						</div>
						<p class="text-surface-400-600">{m.noAuditAssignments()}</p>
					</div>
				{/if}
			</div>
		</div>
	</div>
</div>

{#if tocPanelOpen}
	<div class="fixed inset-0 z-60 lg:hidden">
		<button
			type="button"
			class="absolute inset-0 w-full bg-black/50"
			aria-label={m.close()}
			onclick={() => (tocPanelOpen = false)}
		></button>
		<div
			bind:this={tocDrawer}
			class="absolute inset-y-0 left-0 w-80 max-w-[85vw] overflow-y-auto bg-surface-50-950 p-2 shadow-xl"
			role="dialog"
			aria-modal="true"
			aria-label={m.tableOfContents()}
			tabindex="-1"
			onkeydown={trapFocus}
		>
			<div class="flex items-center justify-between px-2 py-1 font-semibold">
				{m.tableOfContents()}
				<button
					type="button"
					class="btn btn-sm"
					aria-label={m.close()}
					onclick={() => (tocPanelOpen = false)}
				>
					<i class="fa-solid fa-xmark"></i>
				</button>
			</div>
			{@render toc()}
		</div>
	</div>
{/if}

<!-- History Modal -->
{#if showHistoryModal && assignment?.events?.length > 0}
	<div class="fixed inset-0 bg-black/50 z-40" onclick={closeHistoryModal} role="presentation"></div>
	<div class="fixed inset-0 z-50 flex items-center justify-center p-4">
		<div
			class="bg-surface-50-950 rounded-lg shadow-xl max-w-2xl w-full max-h-[80vh] flex flex-col"
			onclick={(e) => e.stopPropagation()}
			role="dialog"
			aria-modal="true"
			aria-labelledby="history-modal-title"
		>
			<!-- Header -->
			<div class="flex items-center justify-between p-4 border-b">
				<h2 id="history-modal-title" class="h4 font-semibold">
					<i class="fa-solid fa-clock-rotate-left text-primary-500 mr-2"></i>
					{m.eventsHistory()}
				</h2>
				<button
					class="btn btn-sm preset-ghost-surface"
					onclick={closeHistoryModal}
					aria-label={m.close()}
				>
					<i class="fa-solid fa-times"></i>
				</button>
			</div>

			<!-- Content -->
			<div class="p-4 overflow-y-auto flex-1">
				<div class="mb-3">
					<span class="text-sm text-surface-600-400">
						{complianceAssessment.name}
					</span>
				</div>

				<div class="space-y-3">
					{#each assignment.events as event}
						<div class="flex gap-3">
							<div class="flex flex-col items-center">
								<div
									class="w-2 h-2 rounded-full mt-1.5 flex-shrink-0 {event.event_type ===
									'changes_requested'
										? 'bg-red-400'
										: event.event_type === 'closed'
											? 'bg-emerald-500'
											: event.event_type === 'submitted'
												? 'bg-blue-400'
												: event.event_type === 'in_progress'
													? 'bg-amber-400'
													: 'bg-surface-300-700'}"
								></div>
								<div class="w-px flex-1 bg-surface-200-800 mt-1"></div>
							</div>
							<div class="pb-3 flex-1">
								<div class="flex items-center gap-2 text-sm">
									<span
										class="font-medium px-1.5 py-0.5 rounded text-xs {event.event_type ===
										'changes_requested'
											? 'bg-red-100 text-red-700'
											: event.event_type === 'closed'
												? 'bg-green-100 text-green-700'
												: event.event_type === 'submitted'
													? 'bg-blue-100 text-blue-700'
													: event.event_type === 'in_progress'
														? 'bg-orange-100 text-orange-700'
														: 'bg-surface-200-800 text-surface-700-300'}"
									>
										{safeTranslate(event.event_type)}
									</span>
									<span class="text-surface-600-400 text-xs">
										{formatEventActor(event.event_actor)}
									</span>
								</div>
								<span class="text-surface-400-600 text-xs">
									{formatDate(new Date(event.created_at), true, getLocale())}
								</span>
								{#if event.event_notes}
									<div
										class="mt-1.5 text-sm text-surface-700-300 whitespace-pre-line bg-surface-100-900 border border-surface-100-900 rounded-md px-3 py-2"
									>
										{event.event_notes}
									</div>
								{/if}
							</div>
						</div>
					{/each}
				</div>
			</div>

			<!-- Footer -->
			<div class="p-4 border-t bg-surface-100-900 rounded-b-lg">
				<button class="btn preset-filled-surface-900-100 w-full" onclick={closeHistoryModal}>
					{m.close()}
				</button>
			</div>
		</div>
	</div>
{/if}
