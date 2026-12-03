<script lang="ts">
	import type { PageData } from './$types';
	import { m } from '#paraglide/messages.js';
	import { refreshAll } from '$app/navigation';
	import { goto } from '#lib/utils/breadcrumbs.js';
	import { getSecureRedirect } from '#lib/utils/helpers.js';
	import { page } from '$app/state';
	import { getModalStore } from '#lib/components/Modals/stores.js';
	import PromptConfirmModal from '#lib/components/Modals/PromptConfirmModal.svelte';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import AutocompleteSelect from '#lib/components/Forms/AutocompleteSelect.svelte';
	import { defaults, superForm } from 'sveltekit-superforms';
	import { zod4 as zod } from 'sveltekit-superforms/adapters';
	import { z } from 'zod';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import { safeTranslate } from '#lib/utils/i18n.js';

	let { data }: { data: PageData } = $props();

	const modalStore = getModalStore();
	const toastStore = getToastStore();

	const isProjectGate = (step: any) => step.kind === 'gate' && !!data.journey?.project;
	const gatePending = (step: any) =>
		['submitted', 'change_requested'].includes(step.validation?.status);

	async function requestValidation(stepId: string) {
		const response = await fetch(`/journeys/${page.params.id}/step/${stepId}/request-validation`, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: '{}'
		});
		await toastRefusal(response);
		refreshAll();
	}

	async function toastRefusal(response: Response) {
		if (response.ok) return;
		const body = await response.json().catch(() => ({}));
		const code = body?.error ?? body?.status?.[0];
		toastStore.trigger({
			message: code ? safeTranslate(code) : m.anErrorOccurred(),
			background: 'preset-filled-error-500',
			timeout: 6000
		});
	}

	// Four-state progress counts
	const stepTotal = $derived(data.steps.length || 1);
	const stepCounts = $derived({
		done: data.steps.filter((s: any) => s.status === 'done').length,
		in_progress: data.steps.filter((s: any) => s.status === 'in_progress').length,
		skipped: data.steps.filter((s: any) => s.status === 'skipped').length,
		not_started: data.steps.filter((s: any) => s.status === 'not_started').length
	});

	const STATUS_STYLES: Record<
		string,
		{ label: () => string; icon: string; bg: string; text: string; dot: string }
	> = {
		not_started: {
			label: () => m.notStarted(),
			icon: 'fa-circle',
			bg: 'bg-gray-100',
			text: 'text-gray-500',
			dot: 'bg-gray-300 border-gray-300'
		},
		in_progress: {
			label: () => m.inProgress(),
			icon: 'fa-circle-half-stroke',
			bg: 'bg-amber-50',
			text: 'text-amber-600',
			dot: 'bg-amber-400 border-amber-400'
		},
		done: {
			label: () => m.done(),
			icon: 'fa-circle-check',
			bg: 'bg-green-50',
			text: 'text-green-600',
			dot: 'bg-green-500 border-green-500'
		},
		skipped: {
			label: () => m.skipped(),
			icon: 'fa-forward',
			bg: 'bg-gray-50',
			text: 'text-gray-400',
			dot: 'bg-gray-200 border-gray-300'
		}
	};

	async function updateStepStatus(stepId: string, newStatus: string) {
		const response = await fetch(`/journeys/${page.params.id}/step/${stepId}`, {
			method: 'PATCH',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ status: newStatus })
		});
		await toastRefusal(response);
		refreshAll();
	}

	function buildQueryString(params: Record<string, unknown> | null | undefined): string {
		if (!params || typeof params !== 'object') return '';
		const parts: string[] = [];
		for (const [key, value] of Object.entries(params)) {
			if (value == null) continue;
			if (Array.isArray(value)) {
				const joined = value
					.filter((v) => v != null)
					.map((v) => String(v))
					.join(',');
				if (joined) parts.push(`${encodeURIComponent(key)}=${encodeURIComponent(joined)}`);
			} else {
				parts.push(`${encodeURIComponent(key)}=${encodeURIComponent(String(value))}`);
			}
		}
		return parts.length ? `?${parts.join('&')}` : '';
	}

	function getStepLink(step: any): string | null {
		// target_url takes precedence: supports generic routes like /reporting or /settings.
		if (step.target_url && typeof step.target_url === 'string') {
			if (!getSecureRedirect(step.target_url)) return null;
			return `${step.target_url}${buildQueryString(step.target_params)}`;
		}
		if (!step.target_model) return null;
		const folderId = data.journey?.folder?.id;
		const extraQs = buildQueryString(step.target_params);
		if (step.target_ref) {
			return `/${step.target_model}/${step.target_ref}${extraQs}`;
		}
		if (folderId) {
			const sep = extraQs ? '&' : '';
			return `/${step.target_model}?folder=${folderId}${sep}${extraQs.slice(1)}`;
		}
		return `/${step.target_model}${extraQs}`;
	}

	// --- Edit mode for step links ---
	let editMode = $state(false);

	// One picker per direct-link step. Eager for now (fetches the target
	// collection page by page) — pass `lazy` for server-side search via
	// /<target_model>/autocomplete if step targets grow into large collections.
	const editableSteps: any[] = (data.steps ?? []).filter(
		(s: any) => s.target_model && s.target_ref != null
	);
	const stepLinkSchema = z.object(
		Object.fromEntries(
			editableSteps.map((s: any) => [s.id, z.array(z.string()).optional().nullable()])
		)
	);
	const stepLinkForm = superForm(
		defaults(
			Object.fromEntries(editableSteps.map((s: any) => [s.id, s.target_ref ? [s.target_ref] : []])),
			zod(stepLinkSchema)
		),
		{
			SPA: true,
			validators: zod(stepLinkSchema),
			dataType: 'json',
			invalidateAll: false,
			applyAction: false,
			resetForm: false,
			taintedMessage: false,
			validationMethod: 'auto'
		}
	);
	// Only persist changes after the user actually interacted with a picker —
	// hydration edge cases (e.g. an unreadable target) must not PATCH on load.
	let touchedStepPickers: Record<string, boolean> = $state({});

	function onStepTargetRefChange(step: any, value: unknown) {
		if (!touchedStepPickers[step.id]) return;
		const targetRef = (Array.isArray(value) ? (value[0] ?? null) : value) || null;
		// Compare against the live server state, not the load-time snapshot in
		// editableSteps — after a PATCH + refreshAll the snapshot is stale and
		// would silently drop a revert to the original value.
		const liveStep = (data.steps ?? []).find((s: any) => s.id === step.id);
		const currentRef = (liveStep ? liveStep.target_ref : step.target_ref) ?? null;
		if (targetRef === currentRef) return;
		updateStepTargetRef(step.id, targetRef);
	}

	async function updateStepTargetRef(stepId: string, targetRef: string | null) {
		await fetch(`/journeys/${page.params.id}/step/${stepId}`, {
			method: 'PATCH',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ target_ref: targetRef })
		});
		refreshAll();
	}

	let renaming = $state(false);
	let renameValue = $state('');

	function startRename() {
		renameValue = data.journey?.name ?? '';
		renaming = true;
	}

	async function submitRename() {
		const trimmed = renameValue.trim();
		if (!trimmed || trimmed === data.journey?.name) {
			renaming = false;
			return;
		}
		await fetch(`/journeys/${page.params.id}/rename`, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ name: trimmed })
		});
		renaming = false;
		refreshAll();
	}

	let compactMode = $state(false);
	let upgrading = $state(false);

	async function upgradeJourney() {
		upgrading = true;
		try {
			const response = await fetch(`/journeys/${page.params.id}/upgrade`, { method: 'POST' });

			if (response.ok) {
				refreshAll();
			}
		} catch (e) {
			console.error('Failed to upgrade journey', e);
		} finally {
			upgrading = false;
		}
	}

	function deleteJourney() {
		modalStore.trigger({
			type: 'component',
			title: m.deleteJourney(),
			body: m.deleteJourneyConfirm(),
			component: {
				ref: PromptConfirmModal,
				props: {
					bodyComponent: undefined
				}
			},
			response: async (confirmed: boolean) => {
				if (!confirmed) return;

				const response = await fetch(`/journeys/${page.params.id}`, { method: 'DELETE' });

				if (response.ok) {
					goto('/presets', { label: m.presets(), breadcrumbAction: 'replace' });
				}
			}
		});
	}
</script>

{#if !data.journey}
	<div class="flex flex-col items-center justify-center p-10">
		<p class="text-surface-600-400 mb-4">{m.journeyNotFound()}</p>
		<a href="/presets" class="btn preset-tonal-surface border border-surface-500">
			<i class="fa-solid fa-arrow-left mr-2"></i>
			{m.presets()}
		</a>
	</div>
{:else}
	<div class="flex flex-col lg:flex-row gap-6 p-2">
		<!-- Main content -->
		<div class="flex-1 min-w-0 space-y-4">
			<!-- Header -->
			<div
				class="rounded-lg border border-surface-200-800 bg-surface-50-950 shadow-sm overflow-hidden"
			>
				<div class="bg-gradient-to-r from-violet-600 to-indigo-600 px-4 py-3">
					<div class="flex items-start gap-3">
						<a
							href="/presets"
							class="mt-0.5 flex items-center justify-center w-8 h-8 rounded-md text-violet-200 hover:text-white hover:bg-white/10 transition-colors"
						>
							<i class="fa-solid fa-arrow-left"></i>
						</a>
						<div class="flex-1 min-w-0">
							{#if renaming}
								<form
									class="flex items-center gap-2"
									onsubmit={(e) => {
										e.preventDefault();
										submitRename();
									}}
								>
									<input
										type="text"
										class="input input-sm bg-surface-50-950 text-surface-800-200 placeholder-surface-500 border-white/30 focus:border-white rounded-md text-lg font-semibold flex-1 min-w-0"
										bind:value={renameValue}
										autofocus
										onkeydown={(e) => {
											if (e.key === 'Escape') renaming = false;
										}}
									/>
									<button
										type="submit"
										class="btn btn-sm bg-white/20 text-white hover:bg-white/30"
										title={m.save()}
									>
										<i class="fa-solid fa-check"></i>
									</button>
									<button
										type="button"
										class="btn btn-sm bg-white/10 text-white/70 hover:bg-white/20"
										onclick={() => (renaming = false)}
										title={m.cancel()}
									>
										<i class="fa-solid fa-xmark"></i>
									</button>
								</form>
							{:else}
								<div class="flex items-center gap-2 group">
									<h2 class="text-lg font-semibold text-white" data-testid="journey-header-name">
										{data.journey.name}
									</h2>
									<button
										type="button"
										class="text-violet-200 hover:text-white opacity-0 group-hover:opacity-100 transition-opacity"
										onclick={startRename}
										title={m.rename()}
									>
										<i class="fa-solid fa-pen text-xs"></i>
									</button>
								</div>
							{/if}
							{#if data.journey.folder?.str}
								<span
									class="inline-flex items-center gap-1.5 rounded-full bg-white/15 px-2.5 py-0.5 text-[11px] font-medium text-violet-100 mt-1 max-w-fit"
								>
									<i class="fa-solid fa-sitemap text-[9px]"></i>
									<span class="truncate">{data.journey.folder.str}</span>
								</span>
							{/if}
							{#if data.journey.description}
								<p class="text-sm text-violet-100 mt-0.5">{data.journey.description}</p>
							{/if}
						</div>
					</div>
				</div>
				<!-- Toolbar -->
				<div class="flex items-center gap-2 px-4 py-2.5">
					{#if data.journey.latest_version && data.journey.latest_version > data.journey.applied_version}
						<button
							type="button"
							class="btn btn-sm preset-filled-warning-500"
							onclick={upgradeJourney}
							disabled={upgrading}
						>
							<i class="fa-solid fa-arrow-up mr-1"></i>
							{m.upgradeAvailable()}
						</button>
					{/if}
					<button
						type="button"
						class="btn btn-sm preset-tonal-surface border border-surface-500"
						data-testid="journey-toggle-descriptions"
						onclick={() => (compactMode = !compactMode)}
						title={compactMode ? m.showDescriptions() : m.hideDescriptions()}
					>
						<i class="fa-solid {compactMode ? 'fa-expand' : 'fa-compress'} mr-1"></i>
						{compactMode ? m.showDescriptions() : m.hideDescriptions()}
					</button>
					<button
						type="button"
						class="btn btn-sm preset-tonal-surface border border-surface-500"
						onclick={() => (editMode = !editMode)}
					>
						<i class="fa-solid {editMode ? 'fa-check' : 'fa-pen'} mr-1"></i>
						{editMode ? m.doneEditing() : m.editStepLinks()}
					</button>
					<div class="flex-1"></div>
					<button
						type="button"
						class="btn btn-sm preset-tonal-surface border border-red-200 text-red-500 hover:bg-red-50 hover:border-red-300"
						data-testid="journey-delete-btn"
						onclick={deleteJourney}
					>
						<i class="fa-solid fa-trash-can mr-1"></i>
						{m.delete()}
					</button>
				</div>
			</div>

			<!-- Progress bar (four-state) -->
			<div class="rounded-lg border border-surface-200-800 bg-surface-50-950 p-4 shadow-sm">
				<div class="flex items-center justify-between mb-2">
					<span
						class="font-medium text-sm text-surface-800-200"
						data-testid="journey-progress-title">{m.journeyProgress()}</span
					>
					<span
						class="text-sm font-mono text-surface-600-400"
						data-testid="journey-progress-percent">{data.stats.progress_percent ?? 0}%</span
					>
				</div>
				<div class="flex h-2.5 rounded-full bg-surface-100-900 overflow-hidden">
					{#if stepCounts.done}
						<div
							class="h-full bg-green-500 transition-all duration-500"
							style="width: {(stepCounts.done / stepTotal) * 100}%"
						></div>
					{/if}
					{#if stepCounts.in_progress}
						<div
							class="h-full bg-amber-400 transition-all duration-500"
							style="width: {(stepCounts.in_progress / stepTotal) * 100}%"
						></div>
					{/if}
					{#if stepCounts.skipped}
						<div
							class="h-full bg-surface-300-700 transition-all duration-500"
							style="width: {(stepCounts.skipped / stepTotal) * 100}%"
						></div>
					{/if}
				</div>
				<div class="flex flex-wrap items-center gap-x-4 gap-y-1 mt-2 text-xs text-surface-600-400">
					<span class="flex items-center gap-1.5" data-testid="journey-count-done">
						<span class="inline-block w-2 h-2 rounded-full bg-green-500"></span>
						{m.done()}
						{stepCounts.done}
					</span>
					<span class="flex items-center gap-1.5">
						<span class="inline-block w-2 h-2 rounded-full bg-amber-400"></span>
						{m.inProgress()}
						{stepCounts.in_progress}
					</span>
					<span class="flex items-center gap-1.5">
						<span class="inline-block w-2 h-2 rounded-full bg-surface-300-700"></span>
						{m.skipped()}
						{stepCounts.skipped}
					</span>
					<span class="flex items-center gap-1.5">
						<span
							class="inline-block w-2 h-2 rounded-full bg-surface-100-900 border border-surface-300-700"
						></span>
						{m.notStarted()}
						{stepCounts.not_started}
					</span>
				</div>
			</div>

			<!-- Steps with timeline -->
			<div class="relative">
				{#each data.steps as step, i}
					{@const style = STATUS_STYLES[step.status] || STATUS_STYLES.not_started}
					{@const link = getStepLink(step)}
					{@const isLast = i === data.steps.length - 1}
					<div class="relative flex gap-4 {isLast ? '' : 'pb-3'}" data-testid="journey-step-{i}">
						{#if !isLast}
							<div
								class="absolute left-[0.8125rem] top-[1.75rem] bottom-0 w-0.5 {step.status ===
								'done'
									? 'bg-green-500'
									: 'bg-gray-400'}"
							></div>
						{/if}
						<!-- Timeline dot -->
						<div class="relative flex flex-col items-center" style="min-width: 2rem;">
							<div
								class="w-7 h-7 rounded-full border-2 flex items-center justify-center text-xs font-semibold {style.dot} {step.status ===
								'done'
									? 'text-white'
									: step.status === 'in_progress'
										? 'text-white'
										: 'text-surface-600-400 bg-surface-50-950'}"
							>
								{#if step.status === 'done'}
									<i class="fa-solid fa-check text-[10px]"></i>
								{:else if step.status === 'skipped'}
									<i class="fa-solid fa-forward text-[9px] text-surface-500"></i>
								{:else}
									{i + 1}
								{/if}
							</div>
						</div>

						<!-- Step card -->
						<div
							class="flex-1 min-w-0 rounded-lg border bg-surface-50-950 shadow-sm {step.status ===
							'in_progress'
								? 'border-amber-200'
								: step.status === 'done'
									? 'border-green-200'
									: 'border-surface-200-800'} p-3.5"
						>
							<div class="flex items-start gap-3">
								<div class="flex-1 min-w-0">
									<div class="flex items-center gap-2">
										{#if link}
											<Anchor
												href={link}
												breadcrumbAction="push"
												label={step.title}
												class="font-medium text-surface-800-200 hover:text-violet-600 transition-colors"
											>
												{step.title}
												<i
													class="fa-solid fa-arrow-up-right-from-square text-[10px] ml-1 opacity-40"
												></i>
											</Anchor>
										{:else}
											<h4 class="font-medium text-surface-800-200">{step.title}</h4>
										{/if}
										<span
											class="inline-flex items-center rounded-full px-2 py-0.5 text-[11px] leading-tight {style.bg} {style.text}"
											data-testid="journey-step-{i}-status"
										>
											{style.label()}
										</span>
										{#if step.kind === 'gate'}
											<span
												class="inline-flex items-center rounded-full px-2 py-0.5 text-[11px] leading-tight bg-amber-100 text-amber-800"
												data-testid="journey-step-{i}-gate"
											>
												{m.gate()}
											</span>
										{/if}
										{#if step.family}
											<span class="text-[11px] text-surface-600-400">{step.family}</span>
										{/if}
									</div>
									{#if step.validation}
										<Anchor
											href="/validation-flows/{step.validation.id}"
											class="mt-1 inline-flex items-center gap-2 text-xs text-surface-600-400 hover:text-violet-600"
											data-testid="journey-step-{i}-validation"
										>
											<i class="fa-solid fa-stamp"></i>
											<span class="font-mono">{step.validation.ref_id}</span>
											<span class="font-medium">{safeTranslate(step.validation.status)}</span>
											{#if step.validation.approver}
												<span>{step.validation.approver}</span>
											{/if}
										</Anchor>
									{/if}
									{#if step.description && !compactMode}
										<p class="text-sm text-surface-600-400 mt-1">{step.description}</p>
									{/if}
									{#if editMode && step.target_ref != null && step.target_model}
										<div
											class="mt-2 max-w-xs"
											onfocusin={() => (touchedStepPickers[step.id] = true)}
										>
											<AutocompleteSelect
												form={stepLinkForm}
												field={step.id}
												optionsEndpoint={step.target_model}
												optionsInfoFields={{
													fields: [{ field: 'folder', path: 'str' }]
												}}
												nullable
												placeholder={m.noLinkedObject()}
												onChange={(value) => onStepTargetRefChange(step, value)}
											/>
										</div>
									{/if}
								</div>

								<!-- Actions -->
								<div class="flex items-center gap-1.5 shrink-0">
									{#if isProjectGate(step) && step.status !== 'done' && step.status !== 'skipped'}
										{#if !gatePending(step)}
											<button
												type="button"
												class="btn btn-sm preset-filled-warning-500"
												data-testid="journey-step-{i}-request-validation"
												onclick={() => requestValidation(step.id)}
											>
												<i class="fa-solid fa-stamp mr-1"></i>
												{m.requestValidation()}
											</button>
										{/if}
										{#if step.status === 'in_progress'}
											<button
												type="button"
												class="btn btn-sm preset-tonal-surface border border-surface-500"
												data-testid="journey-step-{i}-skip"
												title={m.markAsSkippedTooltip()}
												onclick={() => updateStepStatus(step.id, 'skipped')}
											>
												{m.markAsSkipped()}
											</button>
										{/if}
									{:else if step.status === 'not_started'}
										<button
											type="button"
											class="btn btn-sm preset-filled-warning-500"
											data-testid="journey-step-{i}-start"
											title={m.startStepTooltip()}
											onclick={async () => {
												await updateStepStatus(step.id, 'in_progress');
												const href = getStepLink(step);
												if (href) goto(href, { label: step.title, breadcrumbAction: 'push' });
											}}
										>
											{m.startStep()}
										</button>
									{:else if step.status === 'in_progress'}
										<button
											type="button"
											class="btn btn-sm preset-filled-success-500"
											data-testid="journey-step-{i}-mark-done"
											title={m.markAsDoneTooltip()}
											onclick={() => updateStepStatus(step.id, 'done')}
										>
											<i class="fa-solid fa-check mr-1"></i>
											{m.markAsDone()}
										</button>
										<button
											type="button"
											class="btn btn-sm preset-tonal-surface border border-surface-500"
											data-testid="journey-step-{i}-skip"
											title={m.markAsSkippedTooltip()}
											onclick={() => updateStepStatus(step.id, 'skipped')}
										>
											{m.markAsSkipped()}
										</button>
									{:else if (step.status === 'done' || step.status === 'skipped') && !(isProjectGate(step) && step.validation?.status === 'accepted')}
										<button
											type="button"
											class="btn btn-sm preset-tonal-surface border border-surface-500"
											data-testid="journey-step-{i}-reset"
											onclick={() => updateStepStatus(step.id, 'not_started')}
											title={m.resetStepTooltip()}
										>
											<i class="fa-solid fa-rotate-left"></i>
										</button>
									{/if}
								</div>
							</div>
						</div>
					</div>
				{/each}
			</div>
		</div>

		<!-- Stats sidebar -->
		<div class="lg:w-72 shrink-0 space-y-4">
			<div
				class="rounded-lg border border-surface-200-800 bg-surface-50-950 p-4 shadow-sm space-y-3"
			>
				<h3 class="font-semibold text-sm text-surface-800-200">{m.stats()}</h3>
				<div class="space-y-2 text-sm">
					<div class="flex justify-between">
						<span class="text-surface-600-400">{m.assets()}</span>
						<span class="font-mono text-surface-800-200">{data.stats.assets ?? 0}</span>
					</div>
					<div class="flex justify-between">
						<span class="text-surface-600-400">{m.riskScenarios()}</span>
						<span class="font-mono text-surface-800-200">{data.stats.risk_scenarios ?? 0}</span>
					</div>
					<div class="flex justify-between">
						<span class="text-surface-600-400">{m.appliedControls()}</span>
						<span class="font-mono text-surface-800-200">{data.stats.applied_controls ?? 0}</span>
					</div>
				</div>
			</div>

			{#if data.stats.compliance && Object.keys(data.stats.compliance).length > 0}
				<div
					class="rounded-lg border border-surface-200-800 bg-surface-50-950 p-4 shadow-sm space-y-3"
				>
					<h3 class="font-semibold text-sm text-surface-800-200">{m.compliance()}</h3>
					{#each Object.entries(data.stats.compliance) as [, info]}
						{@const compInfo = info as {
							name: string;
							total: number;
							assessed: number;
							percent: number;
						}}
						<div class="space-y-1">
							<div class="flex justify-between text-sm">
								<span class="text-surface-600-400 truncate mr-2">{compInfo.name}</span>
								<span class="font-mono shrink-0 text-surface-800-200">{compInfo.percent}%</span>
							</div>
							<div class="h-1.5 rounded-full bg-surface-100-900 overflow-hidden">
								<div
									class="h-full rounded-full bg-sky-500"
									style="width: {compInfo.percent}%"
								></div>
							</div>
						</div>
					{/each}
				</div>
			{/if}
		</div>
	</div>
{/if}
