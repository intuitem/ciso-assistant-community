<script lang="ts">
	import { tick } from 'svelte';
	import { complianceResultTailwindColorMap } from '#lib/utils/constants.js';
	import RadioGroup from '#lib/components/Forms/RadioGroup.svelte';
	import Question from '#lib/components/Forms/Question.svelte';
	import { m } from '#paraglide/messages.js';
	import type { PageData } from './$types';
	import MarkdownRenderer from '#lib/components/MarkdownRenderer.svelte';
	import {
		getFieldVisibility,
		hasComputedResult,
		computeRequirementScoreAndResult,
		resultBadgeStyle,
		requirementResultOptions
	} from '#lib/utils/helpers.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { page } from '$app/state';
	import { deserialize } from '$app/forms';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import { canPerformActionOnObject } from '#lib/utils/access-control.js';
	import { URL_MODEL_MAP } from '#lib/utils/crud.js';

	interface Props {
		data: PageData;
	}

	let { data }: Props = $props();

	const complianceAssessment = $derived(data.compliance_assessment);
	const canEdit = $derived(
		canPerformActionOnObject({
			user: page.data.user,
			action: 'change',
			model: URL_MODEL_MAP['requirement-assessments'].name,
			object: complianceAssessment
		})
	);

	// Field visibility for auditor role
	const fieldVis = $derived(getFieldVisibility(complianceAssessment, 'auditor'));
	const showAnswers = $derived(fieldVis.showAnswers);
	const showResult = $derived(fieldVis.showResult);
	const showObservation = $derived(fieldVis.showObservation);

	const possible_options = $derived(
		requirementResultOptions(
			page.data.settings?.disable_partially_compliant_result,
			currentRequirementAssessment?.result
		)
	);

	const requirementHashmap = Object.fromEntries(
		data.requirements.map((requirement: Record<string, any>) => [requirement.id, requirement])
	);

	// URN-keyed hashmap for O(1) parent lookup
	const requirementsByUrn = Object.fromEntries(
		data.requirements
			.filter((r: Record<string, any>) => r.urn)
			.map((r: Record<string, any>) => [r.urn, r])
	);

	// Build unified navigation: assessable items + splash nodes, ordered by order_id
	type NavItem =
		| { type: 'assessment'; data: (typeof data.requirement_assessments)[0] }
		| { type: 'splash'; data: Record<string, any> };

	const requirementAssessments = $state(
		data.requirement_assessments.map((ra: Record<string, any>) => ({ ...ra }))
	);

	const assessmentItems: NavItem[] = requirementAssessments
		.filter((ra: Record<string, any>) => ra.name || ra.description)
		.map((ra: Record<string, any>) => ({ type: 'assessment' as const, data: ra }));

	const splashItems: NavItem[] = data.requirements
		.filter((r: Record<string, any>) => r.display_mode === 'splash')
		.map((r: Record<string, any>) => ({ type: 'splash' as const, data: r }));

	// Merge and sort by order_id
	const navItems: NavItem[] = [...assessmentItems, ...splashItems].sort((a, b) => {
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

	// Only assessable items count for progress
	const assessableItems = navItems.filter((item) => item.type === 'assessment');

	let currentIndex = $state(0);
	let currentNavItem = $derived(navItems[currentIndex]);
	let currentRequirementAssessment = $derived(
		currentNavItem?.type === 'assessment' ? currentNavItem.data : null
	);
	let isReadOnly = $derived(
		complianceAssessment.is_locked ||
			complianceAssessment.status === 'in_review' ||
			!canEdit ||
			data.submittedIds.includes(currentRequirementAssessment?.id)
	);
	let currentSplashNode = $derived(currentNavItem?.type === 'splash' ? currentNavItem.data : null);

	let color = $derived(
		currentRequirementAssessment
			? complianceResultTailwindColorMap[currentRequirementAssessment.result]
			: undefined
	);

	let requirement = $derived(
		currentRequirementAssessment
			? requirementHashmap[currentRequirementAssessment.requirement?.id]
			: currentSplashNode
	);
	let parent = $derived(
		requirement?.parent_urn ? (requirementsByUrn[requirement.parent_urn] ?? null) : null
	);

	let title = $derived(
		requirement?.display_short
			? requirement.display_short
			: parent?.display_short
				? parent.display_short
				: (parent?.description ?? '')
	);

	// Progress tracking (only assessable items count)
	let assessedCount = $derived(
		assessableItems.filter(
			(item) =>
				item.type === 'assessment' && item.data.result && item.data.result !== 'not_assessed'
		).length
	);
	let progressPercent = $derived(
		assessableItems.length > 0 ? Math.round((assessedCount / assessableItems.length) * 100) : 0
	);
	let currentProgressPercent = $derived(
		navItems.length > 0 ? ((currentIndex + 1) / navItems.length) * 100 : 0
	);

	// Slide direction for transitions
	let slideDirection = $state<'next' | 'prev'>('next');
	let transitionKey = $state(0);

	function nextItem() {
		flushObservation();
		slideDirection = 'next';
		if (currentIndex < navItems.length - 1) {
			currentIndex += 1;
		} else {
			currentIndex = 0;
		}
		transitionKey++;
	}

	function previousItem() {
		flushObservation();
		slideDirection = 'prev';
		if (currentIndex > 0) {
			currentIndex -= 1;
		} else {
			currentIndex = navItems.length - 1;
		}
		transitionKey++;
	}

	// svelte-ignore state_referenced_locally
	let result = $state(currentRequirementAssessment?.result ?? null);
	// svelte-ignore state_referenced_locally
	let observation = $state(currentRequirementAssessment?.observation ?? '');
	$effect(() => {
		result = currentRequirementAssessment?.result ?? null;
	});
	// On its own: a result that changes must not replace an observation being typed.
	$effect(() => {
		observation = currentRequirementAssessment?.observation ?? '';
	});

	const toastStore = getToastStore();
	const saveUrl = `/compliance-assessments/${data.compliance_assessment.id}/flash-mode?/updateRequirementAssessment`;

	async function post(body: string): Promise<string> {
		const response = await fetch(saveUrl, { method: 'POST', body });
		return response.text();
	}

	// The action always answers 200; the backend status travels in its data.
	// Returns the saved requirement assessment, or null when it was not saved.
	async function send(
		id: string,
		changes: Record<string, unknown>,
		errorMessage: string
	): Promise<Record<string, any> | null> {
		try {
			const body = JSON.stringify({ id, ...changes });
			// Without a reply the value may be stored or not: sending it again settles that.
			const action = deserialize(await post(body).catch(() => post(body)));
			if (action.type === 'success' && Number(action.data?.status ?? 500) < 400) {
				return action.data?.body as Record<string, any>;
			}
		} catch (error) {
			console.error('Error saving requirement assessment:', error);
		}
		toastStore.trigger({
			message: errorMessage,
			background: 'preset-filled-error-500'
		});
		return null;
	}

	// The saves of one requirement assessment go out one after the other: the backend computes
	// its result from what is stored, so the last reply is then the stored state.
	const queues: Record<string, Promise<unknown>> = {};
	const latest: Record<string, unknown> = {};
	function save(id: string, changes: Record<string, unknown>, errorMessage = m.notSaved()) {
		const field = `${id} ${Object.keys(changes.answers ?? changes)[0]}`;
		latest[field] = changes;
		const saved = (queues[id] ?? Promise.resolve()).then(() =>
			// A slider saves at every step: only the newest of the waiting values is sent.
			latest[field] === changes ? send(id, changes, errorMessage) : null
		);
		queues[id] = saved;
		return saved;
	}

	// Per value, what the server last confirmed. Several saves of one value can be waiting:
	// the last to return decides what is shown, whether it was saved or not.
	const saves: Record<string, { stored: any; open: number }> = {};
	function startSave(key: string, stored: any) {
		const value = (saves[key] ??= { stored, open: 0 });
		value.open += 1;
		return {
			confirm(saved: any) {
				value.stored = saved;
			},
			finish(show: (stored: any) => void) {
				value.open -= 1;
				if (value.open === 0) show(value.stored);
			}
		};
	}

	// Debounce timer for observation saves
	let observationTimer: ReturnType<typeof setTimeout> | null = null;

	function flushObservation() {
		if (observationTimer) {
			clearTimeout(observationTimer);
			observationTimer = null;
			saveObservation(observation);
		}
	}

	function saveObservation(value: string) {
		currentRequirementAssessment.observation = value;
		save(currentRequirementAssessment.id, { observation: value }, m.textRefused());
	}

	function handleObservationInput(value: string) {
		observation = value;
		if (observationTimer) clearTimeout(observationTimer);
		observationTimer = setTimeout(() => saveObservation(value), 500);
	}

	let questionList = $state<Question>();

	async function saveAnswer(urn: string, newAnswer: any) {
		if (!currentRequirementAssessment) return;
		// The user may move on before the save returns: update the one that was sent.
		const ra = currentRequirementAssessment;
		const question = currentQuestions?.[urn];
		const isTyped =
			question?.type === 'text' ||
			(question?.type === 'number' && question.config?.widget !== 'slider');
		const answerSave = startSave(`${ra.id} ${urn}`, ra.answers?.[urn]);
		const resultSave = startSave(ra.id, ra.result);
		if (!ra.answers) ra.answers = {};
		ra.answers[urn] = newAnswer;
		// Optimistic preview from the shared compute helper (kept in sync with
		// the backend aggregation).
		const computed = computeRequirementScoreAndResult(ra, ra.answers);
		if (computed.result !== null) ra.result = computed.result;

		const saved = await save(
			ra.id,
			{ answers: { [urn]: newAnswer } },
			isTyped ? m.textRefused() : m.notSaved()
		);
		if (saved) {
			answerSave.confirm(newAnswer);
			// If the server recomputed a different result/score (e.g. due to logic the
			// optimistic preview cannot mirror), reconcile so the badge matches
			// persisted state.
			resultSave.confirm(saved.result ?? ra.result);
			if (saved.score !== undefined) ra.score = saved.score;
		}
		resultSave.finish((stored) => (ra.result = stored));
		answerSave.finish((stored) => {
			// Typed text stays, so that it is not lost.
			if (isTyped || ra.answers[urn] === stored) return;
			ra.answers[urn] = stored;
			if (ra === currentRequirementAssessment) questionList?.setAnswer(urn, stored);
		});
	}

	let currentQuestions = $derived(
		currentRequirementAssessment
			? (requirementHashmap[currentRequirementAssessment.requirement?.id]?.questions ?? null)
			: null
	);
	let hasQuestions = $derived(currentQuestions != null && Object.keys(currentQuestions).length > 0);
	let currentHasComputedResult = $derived(hasComputedResult(currentQuestions));

	async function updateResult(newResult: string | null) {
		const ra = currentRequirementAssessment;
		const resultSave = startSave(ra.id, ra.result);
		ra.result = newResult;
		const saved = await save(ra.id, { result: newResult });
		if (saved) resultSave.confirm(saved.result ?? newResult);
		resultSave.finish((stored) => (ra.result = stored));
	}

	// Navigation state
	let showNavigation = $state(false);
	let jumpToInput = $state('');

	function jumpToItem(index: number) {
		flushObservation();
		if (index >= 0 && index < navItems.length) {
			slideDirection = index > currentIndex ? 'next' : 'prev';
			currentIndex = index;
			showNavigation = false;
			jumpToInput = '';
			transitionKey++;
		}
	}

	function handleJumpSubmit() {
		const targetIndex = parseInt(jumpToInput) - 1;
		jumpToItem(targetIndex);
	}

	async function focusCheckedResult() {
		await tick();
		document.querySelector<HTMLInputElement>('#flashModeForm input:checked')?.focus();
	}

	function handleKeydown(event: KeyboardEvent) {
		if (event.metaKey || event.ctrlKey || event.altKey) return;
		const key = event.key.toLowerCase();
		const target = event.target as HTMLElement | null;
		const tag = target?.tagName?.toLowerCase();
		const isEditable = target?.isContentEditable;
		// Letters mean nothing to a radio button.
		const isRadio = (target as HTMLInputElement | null)?.type === 'radio';
		if (
			(tag === 'input' || tag === 'textarea' || tag === 'select' || isEditable) &&
			target?.id !== 'jumpInput' &&
			!isRadio
		) {
			return;
		}
		if (key === 'n' || key === 'l') {
			event.preventDefault();
			nextItem();
			if (isRadio) focusCheckedResult();
		} else if (key === 'p' || key === 'h') {
			event.preventDefault();
			previousItem();
			if (isRadio) focusCheckedResult();
		} else if (event.key === 'g') {
			showNavigation = !showNavigation;
			if (showNavigation) {
				setTimeout(() => {
					document.getElementById('jumpInput')?.focus();
				}, 0);
			}
		} else if (key === 'escape') {
			showNavigation = false;
			jumpToInput = '';
		}
	}

	// Color mapping for the left accent bar
	const resultAccentColorMap: Record<string, string> = {
		not_assessed: '#d1d5db',
		partially_compliant: '#fbbf24',
		non_compliant: '#f87171',
		compliant: '#4ade80',
		not_applicable: '#475569'
	};
	let accentColor = $derived(
		currentSplashNode
			? '#a855f7'
			: (resultAccentColorMap[currentRequirementAssessment?.result ?? ''] ?? '#d1d5db')
	);
</script>

<svelte:window onkeydown={handleKeydown} />

<div class="flash-mode-container">
	<div class="flash-card" style="--accent: {accentColor}">
		{#if currentNavItem}
			<!-- Top bar: back link + progress -->
			<div class="flash-header">
				<a href="/compliance-assessments/{data.compliance_assessment.id}" class="back-link">
					<i class="fa-solid fa-arrow-left"></i>
					<span>{m.goBackToAudit()}</span>
				</a>

				<div class="header-right">
					<span class="progress-stat">
						<i class="fa-solid fa-check text-green-400 text-[10px]"></i>
						{assessedCount}/{assessableItems.length}
					</span>
					<div class="relative">
						<button
							class="counter-btn"
							onclick={() => (showNavigation = !showNavigation)}
							title="Click to jump to specific item (or press G)"
						>
							<span class="counter-current">{currentIndex + 1}</span>
							<span class="counter-sep">/</span>
							<span class="counter-total">{navItems.length}</span>
							<kbd>G</kbd>
						</button>

						{#if showNavigation}
							<div class="jump-popover">
								<div class="jump-popover-inner">
									<div
										class="text-xs font-semibold uppercase tracking-wider text-surface-400-600 mb-2"
									>
										Jump to item
									</div>
									<div class="flex gap-2">
										<input
											id="jumpInput"
											bind:value={jumpToInput}
											type="number"
											min="1"
											max={navItems.length}
											placeholder="#"
											class="jump-input"
											onkeydown={(e) => {
												if (e.key === 'Enter') {
													e.preventDefault();
													handleJumpSubmit();
												}
											}}
										/>
										<button class="jump-go-btn" onclick={handleJumpSubmit}>
											<i class="fa-solid fa-arrow-right"></i>
										</button>
									</div>
									<div class="text-[10px] text-surface-400-600 mt-2">
										Enter to jump &middot; Esc to close
									</div>
								</div>
							</div>
						{/if}
					</div>
				</div>
			</div>

			<!-- Progress bar -->
			<div class="progress-track">
				<div class="progress-fill-assessed" style="width: {progressPercent}%"></div>
				<div class="progress-cursor" style="inset-inline-start: {currentProgressPercent}%"></div>
			</div>

			<!-- Read-only banner -->
			{#if isReadOnly}
				<div class="readonly-banner">
					<i class="fa-solid fa-lock"></i>
					<span>
						{complianceAssessment.is_locked
							? m.lockedAssessmentMessage()
							: complianceAssessment.status === 'in_review'
								? m.assessmentInReviewMessage()
								: m.readOnlyNoChangePermissionMessage()}
					</span>
				</div>
			{/if}

			<!-- Main content area with slide transition -->
			<div class="flash-body">
				{#key transitionKey}
					<div
						class="flash-content"
						class:slide-in-right={slideDirection === 'next'}
						class:slide-in-left={slideDirection === 'prev'}
					>
						{#if currentSplashNode}
							<!-- Splash screen: full-page markdown -->
							{#if currentSplashNode.name}
								<div class="content-section-label flex items-center gap-2">
									<i class="fa-solid fa-display text-purple-400 text-sm"></i>
									{currentSplashNode.name}
								</div>
							{/if}
							<div class="content-description">
								<MarkdownRenderer content={currentSplashNode.description} />
							</div>
						{:else if currentRequirementAssessment}
							<div class="content-section-label flex items-center gap-3 flex-wrap">
								<span>{title}</span>
								{#if typeof requirement?.weight === 'number' && Number.isFinite(requirement.weight) && requirement.weight !== 1 && currentRequirementAssessment.assessable}
									<span
										class="badge text-sm font-medium bg-indigo-100 text-indigo-800 dark:bg-surface-800 dark:text-indigo-300"
									>
										{m.requirementWeight()}: {requirement.weight}
									</span>
								{/if}
							</div>

							{#if currentRequirementAssessment.description}
								<div class="content-description">
									<MarkdownRenderer content={currentRequirementAssessment.description} />
								</div>
							{/if}

							{#if requirement?.annotation}
								<div class="content-annotation">
									<div class="annotation-bar"></div>
									<MarkdownRenderer content={requirement.annotation} />
								</div>
							{/if}

							{#if showAnswers && hasQuestions}
								<div class="mt-4">
									<Question
										bind:this={questionList}
										questions={currentQuestions}
										initialValue={currentRequirementAssessment.answers ?? {}}
										field="answers"
										disabled={isReadOnly}
										onChange={saveAnswer}
									/>
								</div>
							{/if}
						{/if}
					</div>
				{/key}
			</div>

			<!-- Controls -->
			<div class="flash-controls">
				{#if currentRequirementAssessment}
					<form id="flashModeForm" action="?/updateRequirementAssessment" method="post">
						{#if showResult}
							{#if currentHasComputedResult}
								<span class="badge text-sm font-semibold" style={resultBadgeStyle(result)}>
									{safeTranslate(result ?? 'not_assessed')}
								</span>
							{:else}
								<RadioGroup
									possibleOptions={possible_options}
									initialValue={currentRequirementAssessment.result}
									classes="w-full"
									colorMap={complianceResultTailwindColorMap}
									disabled={isReadOnly}
									field="result"
									ariaLabel={m.result()}
									onChange={(newValue) => {
										const newResult = result === newValue ? 'not_assessed' : newValue;
										updateResult(newResult);
									}}
									key="id"
									labelKey="label"
								/>
							{/if}
						{/if}
					</form>

					{#if showObservation}
						<textarea
							class="observation-textarea"
							rows="2"
							placeholder="{m.observation()}..."
							value={observation}
							disabled={isReadOnly}
							oninput={(e) => handleObservationInput(e.currentTarget.value)}
						></textarea>
					{/if}
				{/if}

				<div class="nav-row">
					<button class="nav-btn nav-btn-prev" onclick={previousItem}>
						<i class="fa-solid fa-chevron-left text-xs"></i>
						<span>{m.previous()}</span>
						<kbd>H</kbd>
					</button>
					<button class="nav-btn nav-btn-next" onclick={nextItem}>
						<span>{m.next()}</span>
						<i class="fa-solid fa-chevron-right text-xs"></i>
						<kbd>L</kbd>
					</button>
				</div>
			</div>
		{/if}
	</div>
</div>

<style>
	/* ── Layout ── */
	.flash-mode-container {
		display: flex;
		align-items: center;
		justify-content: center;
		min-height: 100vh;
		padding: 1.5rem;
		background: linear-gradient(135deg, #f0f4f8 0%, #e2e8f0 100%);
	}
	:global(.dark) .flash-mode-container {
		background: linear-gradient(135deg, var(--color-surface-950) 0%, var(--color-surface-900) 100%);
	}

	.flash-card {
		display: flex;
		flex-direction: column;
		width: 100%;
		max-width: 56rem;
		min-height: 600px;
		max-height: 90vh;
		background: #fff;
		border-radius: 1rem;
		box-shadow:
			0 1px 3px rgba(0, 0, 0, 0.06),
			0 8px 24px rgba(0, 0, 0, 0.08);
		overflow: hidden;
		border-left: 4px solid var(--accent);
		transition: border-color 0.3s ease;
	}
	:global(.dark) .flash-card {
		background: var(--color-surface-900);
		box-shadow:
			0 1px 3px rgba(0, 0, 0, 0.3),
			0 8px 24px rgba(0, 0, 0, 0.4);
	}

	/* ── Header ── */
	.flash-header {
		display: flex;
		align-items: center;
		justify-content: space-between;
		padding: 0.875rem 1.25rem;
		border-bottom: 1px solid #f1f5f9;
	}
	:global(.dark) .flash-header {
		border-bottom-color: var(--color-surface-800);
	}

	.back-link {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		font-size: 0.8125rem;
		font-weight: 500;
		color: #64748b;
		text-decoration: none;
		transition: color 0.15s;
	}
	.back-link:hover {
		color: #334155;
	}
	:global(.dark) .back-link {
		color: var(--color-surface-400);
	}
	:global(.dark) .back-link:hover {
		color: var(--color-surface-200);
	}

	.header-right {
		display: flex;
		align-items: center;
		gap: 1rem;
	}

	.progress-stat {
		font-size: 0.75rem;
		color: #94a3b8;
		font-weight: 500;
		letter-spacing: 0.01em;
	}

	.counter-btn {
		display: flex;
		align-items: center;
		gap: 0.125rem;
		padding: 0.25rem 0.5rem;
		border-radius: 0.375rem;
		border: 1px solid #e2e8f0;
		background: #f8fafc;
		font-size: 0.8125rem;
		cursor: pointer;
		transition:
			background-color 0.15s,
			border-color 0.15s;
		font-variant-numeric: tabular-nums;
	}
	.counter-btn:hover {
		background: #f1f5f9;
		border-color: #cbd5e1;
	}
	:global(.dark) .counter-btn {
		border-color: var(--color-surface-700);
		background: var(--color-surface-800);
	}
	:global(.dark) .counter-btn:hover {
		background: var(--color-surface-700);
		border-color: var(--color-surface-600);
	}
	.counter-current {
		font-weight: 700;
		color: #1e293b;
	}
	:global(.dark) .counter-current {
		color: var(--color-surface-100);
	}
	.counter-sep {
		color: #cbd5e1;
		margin: 0 0.0625rem;
	}
	:global(.dark) .counter-sep {
		color: var(--color-surface-600);
	}
	.counter-total {
		color: #94a3b8;
	}
	.counter-btn kbd {
		margin-left: 0.375rem;
		font-size: 0.625rem;
		padding: 0.0625rem 0.25rem;
		border-radius: 0.1875rem;
		background: #e2e8f0;
		color: #94a3b8;
		font-family: inherit;
		line-height: 1.4;
	}
	:global(.dark) .counter-btn kbd {
		background: var(--color-surface-700);
		color: var(--color-surface-400);
	}

	/* ── Progress bar ── */
	.progress-track {
		height: 3px;
		background: #f1f5f9;
		position: relative;
		flex-shrink: 0;
	}
	:global(.dark) .progress-track {
		background: var(--color-surface-800);
	}
	.progress-fill-assessed {
		position: absolute;
		top: 0;
		left: 0;
		height: 100%;
		background: #4ade80;
		transition: width 0.4s cubic-bezier(0.22, 1, 0.36, 1);
		border-radius: 0 2px 2px 0;
	}
	.progress-cursor {
		position: absolute;
		top: -2px;
		width: 7px;
		height: 7px;
		background: #3b82f6;
		border-radius: 50%;
		translate: calc(-50% * var(--inline-sign));
		transition: inset-inline-start 0.3s cubic-bezier(0.22, 1, 0.36, 1);
		box-shadow:
			0 0 0 2px #fff,
			0 0 0 3px rgba(59, 130, 246, 0.3);
	}
	:global(.dark) .progress-cursor {
		box-shadow:
			0 0 0 2px var(--color-surface-900),
			0 0 0 3px rgba(59, 130, 246, 0.4);
	}

	/* ── Read-only ── */
	.readonly-banner {
		display: flex;
		align-items: center;
		gap: 0.625rem;
		margin: 0.75rem 1.25rem 0;
		padding: 0.5rem 0.75rem;
		background: #fffbeb;
		border: 1px solid #fde68a;
		border-radius: 0.5rem;
		font-size: 0.8125rem;
		font-weight: 500;
		color: #92400e;
	}
	:global(.dark) .readonly-banner {
		background: color-mix(in oklch, #92400e 22%, var(--color-surface-900));
		border-color: color-mix(in oklch, #fde68a 30%, var(--color-surface-800));
		color: #fcd34d;
	}

	/* ── Body / Content ── */
	.flash-body {
		flex: 1;
		overflow-y: auto;
		overflow-x: hidden;
		padding: 1.5rem 1.5rem 1rem;
		position: relative;
	}

	.flash-content {
		animation-duration: 0.25s;
		animation-timing-function: cubic-bezier(0.22, 1, 0.36, 1);
		animation-fill-mode: both;
	}
	.slide-in-right {
		animation-name: slideInRight;
	}
	.slide-in-left {
		animation-name: slideInLeft;
	}

	@keyframes slideInRight {
		from {
			opacity: 0;
			transform: translateX(calc(40px * var(--inline-sign)));
		}
		to {
			opacity: 1;
			transform: translateX(0);
		}
	}
	@keyframes slideInLeft {
		from {
			opacity: 0;
			transform: translateX(calc(-40px * var(--inline-sign)));
		}
		to {
			opacity: 1;
			transform: translateX(0);
		}
	}

	.content-section-label {
		font-size: 1.125rem;
		font-weight: 700;
		color: #1e293b;
		line-height: 1.4;
		margin-bottom: 1rem;
		letter-spacing: -0.01em;
	}
	:global(.dark) .content-section-label {
		color: var(--color-surface-100);
	}

	.content-description {
		font-size: 0.9375rem;
		line-height: 1.7;
		color: #475569;
	}
	:global(.dark) .content-description {
		color: var(--color-surface-300);
	}
	.content-description :global(p) {
		margin-bottom: 0.5rem;
	}

	.content-annotation {
		position: relative;
		margin-top: 1rem;
		padding: 1rem 1rem 1rem 1.25rem;
		background: #f8fafc;
		border-radius: 0.5rem;
		font-size: 0.875rem;
		line-height: 1.65;
		color: #64748b;
		font-style: italic;
	}
	:global(.dark) .content-annotation {
		background: var(--color-surface-800);
		color: var(--color-surface-400);
	}
	.annotation-bar {
		position: absolute;
		left: 0;
		top: 0.5rem;
		bottom: 0.5rem;
		width: 3px;
		background: #93c5fd;
		border-radius: 2px;
	}

	/* ── Controls ── */
	.flash-controls {
		flex-shrink: 0;
		padding: 1rem 1.25rem 1.25rem;
		border-top: 1px solid #f1f5f9;
		display: flex;
		flex-direction: column;
		gap: 0.75rem;
		background: #fafbfc;
	}
	:global(.dark) .flash-controls {
		border-top-color: var(--color-surface-800);
		background: var(--color-surface-950);
	}

	.observation-textarea {
		width: 100%;
		padding: 0.625rem 0.75rem;
		font-size: 0.8125rem;
		line-height: 1.5;
		border: 1px solid #e2e8f0;
		border-radius: 0.5rem;
		field-sizing: content;
		resize: vertical;
		min-height: 3.5rem;
		max-height: 40vh;
		background: #fff;
		color: #334155;
		transition:
			border-color 0.15s,
			box-shadow 0.15s;
		font-family: inherit;
	}
	.observation-textarea::placeholder {
		color: #94a3b8;
	}
	:global(.dark) .observation-textarea {
		border-color: var(--color-surface-700);
		background: var(--color-surface-900);
		color: var(--color-surface-200);
	}
	:global(.dark) .observation-textarea::placeholder {
		color: var(--color-surface-500);
	}
	.observation-textarea:focus {
		outline: none;
		border-color: #93c5fd;
		box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.1);
	}
	.observation-textarea:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}

	/* ── Navigation row ── */
	.nav-row {
		display: flex;
		justify-content: space-between;
		gap: 0.75rem;
	}

	.nav-btn {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		padding: 0.5rem 1rem;
		border-radius: 0.5rem;
		font-size: 0.8125rem;
		font-weight: 600;
		cursor: pointer;
		transition:
			background-color 0.15s,
			color 0.15s;
		border: 1px solid transparent;
	}
	.nav-btn kbd {
		font-size: 0.625rem;
		padding: 0.0625rem 0.3125rem;
		border-radius: 0.1875rem;
		font-family: inherit;
		line-height: 1.4;
	}

	.nav-btn-prev {
		background: #f1f5f9;
		color: #475569;
		border-color: #e2e8f0;
	}
	.nav-btn-prev:hover {
		background: #e2e8f0;
		color: #1e293b;
	}
	.nav-btn-prev kbd {
		background: #e2e8f0;
		color: #94a3b8;
	}
	:global(.dark) .nav-btn-prev {
		background: var(--color-surface-800);
		color: var(--color-surface-300);
		border-color: var(--color-surface-700);
	}
	:global(.dark) .nav-btn-prev:hover {
		background: var(--color-surface-700);
		color: var(--color-surface-100);
	}
	:global(.dark) .nav-btn-prev kbd {
		background: var(--color-surface-700);
		color: var(--color-surface-400);
	}

	.nav-btn-next {
		background: #3b82f6;
		color: #fff;
	}
	.nav-btn-next:hover {
		background: #2563eb;
	}
	.nav-btn-next kbd {
		background: rgba(255, 255, 255, 0.2);
		color: rgba(255, 255, 255, 0.8);
	}

	/* ── Jump popover ── */
	.jump-popover {
		position: absolute;
		top: 100%;
		right: 0;
		margin-top: 0.5rem;
		z-index: 20;
		animation: popIn 0.15s cubic-bezier(0.22, 1, 0.36, 1);
	}
	.jump-popover-inner {
		background: #fff;
		border: 1px solid #e2e8f0;
		border-radius: 0.75rem;
		padding: 1rem;
		box-shadow:
			0 4px 6px -1px rgba(0, 0, 0, 0.05),
			0 10px 20px -2px rgba(0, 0, 0, 0.08);
		min-width: 11rem;
	}
	:global(.dark) .jump-popover-inner {
		background: var(--color-surface-800);
		border-color: var(--color-surface-700);
		box-shadow:
			0 4px 6px -1px rgba(0, 0, 0, 0.3),
			0 10px 20px -2px rgba(0, 0, 0, 0.4);
	}

	@keyframes popIn {
		from {
			opacity: 0;
			transform: translateY(-4px) scale(0.97);
		}
		to {
			opacity: 1;
			transform: translateY(0) scale(1);
		}
	}

	.jump-input {
		flex: 1;
		padding: 0.375rem 0.5rem;
		border: 1px solid #e2e8f0;
		border-radius: 0.375rem;
		font-size: 0.8125rem;
		width: 100%;
		font-variant-numeric: tabular-nums;
	}
	:global(.dark) .jump-input {
		border-color: var(--color-surface-700);
		background: var(--color-surface-900);
		color: var(--color-surface-200);
	}
	.jump-input:focus {
		outline: none;
		border-color: #93c5fd;
		box-shadow: 0 0 0 2px rgba(59, 130, 246, 0.1);
	}

	.jump-go-btn {
		display: flex;
		align-items: center;
		justify-content: center;
		width: 2rem;
		height: 2rem;
		border-radius: 0.375rem;
		background: #3b82f6;
		color: #fff;
		border: none;
		cursor: pointer;
		flex-shrink: 0;
		transition: background 0.15s;
	}
	.jump-go-btn:hover {
		background: #2563eb;
	}
</style>
