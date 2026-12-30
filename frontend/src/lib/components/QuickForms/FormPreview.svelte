<script lang="ts">
	import type { Snippet } from 'svelte';
	import { ruleLabel } from '#lib/components/QuickForms/rule-label.js';
	import { deserialize } from '$app/forms';
	import MarkdownRenderer from '#lib/components/MarkdownRenderer.svelte';
	import Question from '#lib/components/Forms/Question.svelte';
	import { allQuestions } from '#lib/components/QuickForms/form-steps.js';
	import OneByOne from '#lib/components/QuickForms/OneByOne.svelte';
	import ProjectionCard from '#lib/components/QuickForms/ProjectionCard.svelte';
	import RatingOutcomes from '#lib/components/QuickForms/RatingOutcomes.svelte';
	import { m } from '#paraglide/messages.js';
	import { isDark } from '#lib/utils/helpers.js';

	// A quick form answered with trial answers, nothing stored: the library builder's
	// draft and a loaded form both show it, through their own `?/evaluate` action
	// (backend core.quick_form_preview), so the two previews cannot drift.
	interface Props {
		/** The first evaluation, with no answers. */
		initial: any;
		/** Sent with the answers to `?/evaluate`, e.g. which form of a draft. */
		payload?: Record<string, unknown>;
		hint: string;
		/** Header links next to the reset button. */
		actions?: Snippet;
	}

	let { initial, payload = {}, hint, actions }: Props = $props();

	// Trial answers live here and nowhere else — the preview stores nothing.
	let answers = $state<Record<string, any>>({});
	let view = $state<any>(initial);
	let busy = $state(false);

	const COLORS: Record<string, string> = {
		red: 'bg-red-100 text-red-800 ring-red-300 dark:bg-red-950 dark:text-red-200 dark:ring-red-800',
		orange:
			'bg-amber-100 text-amber-900 ring-amber-300 dark:bg-amber-950 dark:text-amber-200 dark:ring-amber-800',
		green:
			'bg-emerald-100 text-emerald-800 ring-emerald-300 dark:bg-emerald-950 dark:text-emerald-200 dark:ring-emerald-800',
		purple:
			'bg-violet-100 text-violet-800 ring-violet-300 dark:bg-violet-950 dark:text-violet-200 dark:ring-violet-800',
		blue: 'bg-sky-100 text-sky-800 ring-sky-300 dark:bg-sky-950 dark:text-sky-200 dark:ring-sky-800'
	};
	// Library data reaches an inline style: only a bare hex colour gets through.
	const HEX_COLOR = /^#[0-9a-fA-F]{3,8}$/;
	const NEUTRAL =
		'bg-surface-100 text-surface-700 ring-surface-300 dark:bg-surface-900 dark:text-surface-300 dark:ring-surface-700';

	const visiblePages = $derived((view?.pages ?? []).filter((p: any) => !p.hidden));
	const formQuestions = $derived(allQuestions(view?.pages ?? []));
	// One page at a time, as the fill view presents it — pages exist to be walked
	// through, and a preview that stacks them tests a form nobody will ever see.
	let pageIndex = $state(0);
	let run = $state(0);
	// Answering can reveal or hide a page, so the index has to stay in range.
	const currentPage = $derived(
		visiblePages[Math.min(pageIndex, Math.max(0, visiblePages.length - 1))]
	);
	const hiddenPages = $derived((view?.pages ?? []).filter((p: any) => p.hidden));
	const allRules = $derived((view?.outcomes_definition ?? []) as any[]);
	// Numeric rules never fire; they are listed with their value instead.
	// Ratings draw as maps below the form, not as yes/no outcomes.
	const rules = $derived(allRules.filter((r) => r.kind !== 'number' && r.kind !== 'rating'));
	const valueRules = $derived(allRules.filter((r) => r.kind === 'number'));
	const fired = $derived((view?.computed_outcome ?? {}) as Record<string, any>);
	const values = $derived((view?.computed_values ?? {}) as Record<string, number>);

	// Every change is re-evaluated by the same engine the live form uses, so the
	// preview cannot quietly disagree with what respondents will get.
	let latest = 0;
	async function evaluate(): Promise<boolean> {
		const request = ++latest;
		busy = true;
		try {
			const body = new FormData();
			body.append('payload', JSON.stringify({ ...payload, answers }));
			const res = await fetch('?/evaluate', { method: 'POST', body });
			const result: any = deserialize(await res.text());
			if (result.type !== 'success' || !result.data) return false;
			// A slower, older reply must not replace a newer one.
			if (request === latest) view = result.data;
			return true;
		} finally {
			if (request === latest) busy = false;
		}
	}

	// The renderer hands back one answer at a time — `(urn, value)`, not a map. Spreading
	// it merged array indices into the answers object, so the payload never carried a
	// single valid question urn and the rail sat at zero.
	function onQuestionChange(urn: string, value: unknown) {
		answers = { ...answers, [urn]: value };
		return evaluate();
	}

	function reset() {
		answers = {};
		pageIndex = 0;
		view = initial;
		latest += 1;
		busy = false;
		run += 1;
	}

	const formatValue = (v: number) => (Number.isInteger(v) ? String(v) : v.toFixed(2));

	const label = (rule: any) => ruleLabel(rule, rule.ref_id);
</script>

{#snippet pageIntro(formPage: any, first = true)}
	{#if first}<div>
			<h2 class="text-lg font-semibold">{formPage.name}</h2>
			{#if formPage.description}
				<MarkdownRenderer content={formPage.description} class="mt-1 text-sm" />
			{/if}
		</div>{/if}
{/snippet}

{#snippet questionInput(
	questions: Record<string, any>,
	onChange: (urn: string, value: unknown) => void
)}
	<Question
		{questions}
		allQuestions={formQuestions}
		initialValue={answers}
		field="answers"
		{onChange}
		single={view.answering_mode === 'modern'}
	/>
{/snippet}

<!-- The fill view is a centred max-w-4xl column with page padding; the form column
     here matches it exactly so the preview renders the form identically. The rail is
     an authoring aid and sits outside that width. -->
<div class="mx-auto max-w-6xl space-y-4 p-4">
	<div class="flex flex-wrap items-end justify-between gap-4">
		<div>
			<h1 class="text-2xl font-bold text-surface-900-100">{view?.name || m.preview()}</h1>
			<p class="text-sm text-surface-500">{hint}</p>
		</div>
		<div class="flex items-center gap-2">
			{#if busy}<span class="text-xs text-surface-400"
					><i class="fa-solid fa-spinner fa-spin"></i></span
				>{/if}
			<button type="button" class="btn btn-sm preset-tonal" onclick={reset}>
				<i class="fa-solid fa-rotate-left mr-1"></i>{m.lbQuickFormPreviewReset()}
			</button>
			{@render actions?.()}
		</div>
	</div>

	<div class="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_18rem]">
		<div class="w-full max-w-4xl space-y-4">
			{#if view?.description}
				<div class="card bg-surface-50-950 shadow-sm p-4 text-sm">
					<MarkdownRenderer content={view.description} />
				</div>
			{/if}

			{#if visiblePages.length === 0}
				<div class="card bg-surface-50-950 shadow-sm p-6 text-center text-sm text-surface-500">
					{m.quickFormNoPages()}
				</div>
			{:else if view.answering_mode === 'modern'}
				{#key run}
					<div
						class="card flex min-h-[32rem] flex-col overflow-clip border border-surface-200-800 shadow-sm"
					>
						<OneByOne
							pages={view.pages}
							{answers}
							save={onQuestionChange}
							{pageIntro}
							input={questionInput}
						/>
					</div>
				{/key}
			{:else}
				<ol class="flex flex-wrap items-center gap-2 text-sm">
					{#each visiblePages as p, i (p.urn)}
						<li>
							<button
								type="button"
								class="rounded-full border px-3 py-1 transition-colors {i === pageIndex
									? 'border-primary-500 bg-primary-500 text-white'
									: 'border-surface-300-700 hover:border-primary-300'}"
								onclick={() => (pageIndex = i)}
							>
								{i + 1}. {p.name || p.ref_id}
							</button>
						</li>
					{/each}
				</ol>

				{#if currentPage}
					{#key currentPage.urn}
						<section class="card bg-surface-50-950 shadow-sm space-y-4 p-4">
							{@render pageIntro(currentPage)}
							{@render questionInput(currentPage.questions ?? {}, onQuestionChange)}
						</section>
					{/key}

					<div class="flex items-center justify-between">
						<button
							type="button"
							class="btn preset-outlined-surface-500"
							disabled={pageIndex === 0}
							onclick={() => (pageIndex = Math.max(0, pageIndex - 1))}
						>
							<i class="fa-solid fa-chevron-left mr-1"></i>{m.previous()}
						</button>
						<span class="text-sm text-surface-500">{pageIndex + 1} / {visiblePages.length}</span>
						<button
							type="button"
							class="btn preset-filled-primary-500"
							disabled={pageIndex >= visiblePages.length - 1}
							onclick={() => (pageIndex = Math.min(visiblePages.length - 1, pageIndex + 1))}
						>
							{m.next()}<i class="fa-solid fa-chevron-right ml-1"></i>
						</button>
					</div>
				{/if}
			{/if}

			{#if view?.ratings?.length}
				<RatingOutcomes ratings={view.ratings} pages={visiblePages} />
			{/if}

			{#if hiddenPages.length}
				<section class="card border border-dashed border-surface-300-700 p-4">
					<h2 class="text-xs font-semibold uppercase tracking-wide text-surface-500">
						{m.lbQuickFormPreviewHidden()}
						<span class="text-surface-400">({hiddenPages.length})</span>
					</h2>
					<div class="mt-2 flex flex-wrap gap-2">
						{#each hiddenPages as p (p.urn)}
							<span class="rounded-lg bg-surface-100-900 px-2.5 py-1 text-xs text-surface-500"
								>{p.name}</span
							>
						{/each}
					</div>
				</section>
			{/if}
		</div>

		<aside class="space-y-4 lg:sticky lg:top-4 lg:self-start">
			<div class="card bg-surface-50-950 shadow-sm p-4 text-xs">
				<div class="flex justify-between text-surface-500">
					<span>{m.quickFormAnswered()}</span>
					<span class="font-mono"
						>{view?.progress?.answered_count ?? 0}/{view?.progress?.total_count ?? 0}</span
					>
				</div>
				<div class="mt-2 flex justify-between text-surface-500">
					<span>{m.score()}</span>
					<span class="font-mono">{view?.score ?? '—'}</span>
				</div>
				<div class="mt-2 flex justify-between text-surface-500">
					<span>{m.lbQuickFormPreviewComplete()}</span>
					<span class="font-mono">{view?.progress?.complete ? '✓' : '—'}</span>
				</div>
			</div>

			{#if view?.projection?.length}
				<ProjectionCard
					rows={view.projection}
					rules={allRules}
					note={m.projectionSuggestedNote()}
				/>
			{/if}

			{#if rules.length}
				<div class="card bg-surface-50-950 shadow-sm p-4">
					<h3 class="mb-3 text-xs font-semibold uppercase tracking-wide text-surface-500">
						{m.computedOutcomes()}
					</h3>
					<div class="space-y-2">
						{#each rules as rule (rule.ref_id)}
							{@const on = rule.ref_id in fired}
							<div class="flex items-start gap-2 {on ? '' : 'opacity-45'}">
								<i
									class="fa-solid {on
										? 'fa-circle-check text-emerald-500'
										: 'fa-circle text-surface-300'} mt-0.5 text-xs"
								></i>
								<!-- The builder stores a hex colour; the named ones are older forms. -->
								<span
									class="rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ring-inset {COLORS[
										rule.color ?? ''
									] ?? NEUTRAL}"
									style={HEX_COLOR.test(rule.color ?? '') && on
										? `background-color: ${rule.color}; color: ${isDark(rule.color) ? 'white' : 'inherit'}`
										: ''}>{label(rule)}</span
								>
							</div>
						{/each}
					</div>
				</div>
			{/if}

			{#if valueRules.length}
				<div class="card bg-surface-50-950 shadow-sm p-4" data-testid="computed-values">
					<h3 class="mb-3 text-xs font-semibold uppercase tracking-wide text-surface-500">
						{m.computedValues()}
					</h3>
					<div class="space-y-1 text-sm">
						{#each valueRules as rule (rule.ref_id)}
							<div class="flex justify-between gap-2">
								<span class="text-surface-600-400">{label(rule)}</span>
								<span class="font-mono"
									>{view?.scored_complete !== false && rule.ref_id in values
										? formatValue(values[rule.ref_id])
										: '—'}</span
								>
							</div>
						{/each}
					</div>
				</div>
			{/if}
		</aside>
	</div>
</div>
