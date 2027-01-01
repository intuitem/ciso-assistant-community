<script lang="ts">
	import { page as route } from '$app/state';
	import { tick, untrack, type Snippet } from 'svelte';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import { logicalKey } from '#lib/utils/direction.js';
	import { fullScreen } from '#lib/utils/stores.js';
	import { m } from '#paraglide/messages.js';
	import {
		answerText,
		buildSteps,
		completesQuestion,
		firstStep,
		isAnswered,
		nextRemaining
	} from './form-steps';

	interface Props {
		/** Every page of the form, hidden ones included. */
		pages: any[];
		answers: Record<string, any>;
		attachments?: Record<string, any[]>;
		references?: Record<string, any[]>;
		/** Resolves to whether the answer was stored. */
		save: (urn: string, value: unknown) => Promise<boolean>;
		/** The flag is true on the first question of a page. */
		pageIntro: Snippet<[any, boolean]>;
		input: Snippet<[Record<string, any>, (urn: string, value: unknown) => void]>;
		aside?: Snippet<[boolean]>;
		reviewEnd?: Snippet;
		submit?: Snippet;
	}

	let {
		pages,
		answers,
		attachments = {},
		references = {},
		save,
		pageIntro,
		input,
		aside,
		reviewEnd,
		submit
	}: Props = $props();

	const REVIEW = 'review';
	const toastStore = getToastStore();

	const data = $derived({ answers, attachments, references });
	const visiblePages = $derived(pages.filter((p) => !p.hidden));
	const steps = $derived(buildSteps(pages, answers));
	let current = $state(untrack(() => firstStep(steps, data)?.urn ?? REVIEW));
	const index = $derived(steps.findIndex((s) => s.urn === current));
	const step = $derived(steps[index]);
	const questions = $derived(steps.filter((s) => s.question));
	const choiceKeys = $derived(
		!!step?.question &&
			['unique_choice', 'multiple_choice', 'boolean'].includes(step.question.type) &&
			step.question.config?.widget !== 'slider'
	);

	const choiceCount = $derived(
		step?.question?.type === 'boolean' ? 2 : Math.min(step?.question?.choices?.length ?? 0, 10)
	);

	const keyHints = $derived([
		...(choiceKeys ? [m.quickFormKeysChoose({ last: choiceCount % 10 })] : []),
		m.quickFormKeysContinue(),
		...(step?.question?.type === 'text' ? [m.quickFormKeysNewLine()] : [])
	]);

	let root: HTMLElement | null = null;
	let editing = $state(false);
	let moving = $state(false);
	let pending: Promise<boolean> | null = null;
	let unsaved: [string, unknown] | null = null;

	// An answer can hide its own page: carry on with what comes after it.
	$effect.pre(() => {
		if (current !== REVIEW && index < 0) {
			show(editing ? REVIEW : nextRemaining(pages, current, steps)?.urn);
			if (!moving) focusStep();
		}
	});

	async function goTo(target: () => string | undefined) {
		if (moving) return;
		moving = true;
		// Text is saved when its field loses focus.
		(document.activeElement as HTMLElement | null)?.blur();
		if (!pending && unsaved) store(...unsaved);
		const saved = (await pending) ?? true;
		pending = null;
		if (saved) {
			await tick();
			show(target());
		}
		moving = false;
		await focusStep(saved);
	}

	function show(urn: string | undefined) {
		current = urn ?? REVIEW;
		if (current === REVIEW) editing = false;
	}

	async function focusStep(field = true) {
		await tick();
		const input =
			field &&
			root?.querySelector<HTMLElement>(
				'textarea, input[type="number"], input[type="date"], input[type="range"]'
			);
		(input || root)?.focus();
	}

	function next() {
		const from = current;
		return goTo(() => {
			if (current !== from) return current;
			const following = steps[index + 1];
			const followUp =
				following?.question?.depends_on?.question === current && !isAnswered(following, data);
			return editing && !followUp ? REVIEW : following?.urn;
		});
	}
	const previous = () => goTo(() => (step ? steps[index - 1] : steps.at(-1))?.urn);

	function openPage(page: any) {
		editing = false;
		goTo(() => {
			const own = steps.filter((s) => s.page.urn === page.urn);
			return (own.find((s) => !isAnswered(s, data)) ?? own[0])?.urn;
		});
	}

	function edit(urn: string) {
		editing = true;
		goTo(() => urn);
	}

	function store(urn: string, value: unknown) {
		const attempt: [string, unknown] = [urn, value];
		unsaved = attempt;
		pending = save(urn, value)
			.catch(() => {
				toastStore.trigger({ message: m.anErrorOccurred(), background: 'preset-filled-error-500' });
				return false;
			})
			.then((saved) => {
				if (saved && unsaved === attempt) unsaved = null;
				return saved;
			});
		return pending;
	}

	async function answer(urn: string, value: unknown) {
		const saving = store(urn, value);
		if (!completesQuestion(step?.question, value)) return;
		// Long enough to see the choice that was made.
		await Promise.all([saving, new Promise((resolve) => setTimeout(resolve, 350))]);
		if (pending === saving && current === urn) next();
	}

	function onkeydown(e: KeyboardEvent) {
		const target = e.target as HTMLElement;
		if (!step || moving || e.defaultPrevented || e.isComposing || e.repeat) return;
		if (e.metaKey || e.ctrlKey || e.altKey) return;
		if (target !== document.body && !root?.contains(target)) return;
		const field = target.matches('input, textarea');
		if (e.key === 'Enter') {
			if (e.shiftKey || target.matches('input[type="text"], input[type="file"]')) return;
			const control = target.closest<HTMLElement>('button, a, summary');
			const ticking =
				control?.matches('[name="question"]') && step.question?.type === 'multiple_choice';
			if (control && !ticking) return;
			e.preventDefault();
			next();
		} else if (logicalKey(e.key) === 'ArrowLeft' && !field && index > 0) {
			e.preventDefault();
			previous();
		} else if (choiceKeys && /^[0-9]$/.test(e.key)) {
			const choices = root?.querySelectorAll<HTMLElement>('button[name="question"]');
			choices?.[(Number(e.key) + 9) % 10]?.click();
		}
	}
</script>

<svelte:window {onkeydown} />

<div
	class="flex flex-1 flex-col bg-[linear-gradient(165deg,#f3f5f8_0%,#e6ebf0_32%,#f1f4f7_54%,#e2e7ed_100%)] dark:bg-[linear-gradient(165deg,#222c3b_0%,#18202d_32%,#263142_54%,#161e2a_100%)]"
	data-testid="one-by-one"
>
	<ol
		class="dark flex gap-3 overflow-x-auto bg-indigo-950 px-5 pt-2 pb-3 text-white scheme-dark sm:gap-5 sm:px-8"
	>
		{#each visiblePages as page (page.urn)}
			{@const own = steps.filter((s) => s.page.urn === page.urn && s.question)}
			{@const active = step?.page.urn === page.urn}
			<li class="min-w-24 flex-1" title={page.name}>
				<button
					type="button"
					class="w-full py-1 text-left text-sm"
					aria-current={active ? 'step' : undefined}
					onclick={() => openPage(page)}
				>
					<span class="flex gap-0.5">
						{#if !own.length}
							{@const reached = !step || index >= steps.findIndex((s) => s.page.urn === page.urn)}
							<span
								class="h-1.5 flex-1 rounded-full {active
									? 'bg-pink-400'
									: reached
										? 'bg-violet-400'
										: 'bg-white/20'}"
							></span>
						{/if}
						{#each own as s (s.urn)}
							<span
								class="h-1.5 flex-1 rounded-full {s === step
									? 'bg-pink-400'
									: isAnswered(s, data)
										? 'bg-violet-400'
										: 'bg-white/20'}"
							></span>
						{/each}
					</span>
					<span
						class="mt-1.5 flex justify-between gap-2 {active ? 'font-semibold' : 'text-indigo-200'}"
					>
						<span class="truncate">{page.name || page.ref_id}</span>
						{#if own.length}
							<span class="hidden sm:inline"
								>{own.filter((s) => isAnswered(s, data)).length}/{own.length}</span
							>
						{/if}
					</span>
				</button>
			</li>
		{/each}
	</ol>

	<div class="flex flex-1 flex-col lg:flex-row">
		<div class="flex min-w-0 flex-1 px-5 py-8 sm:px-10">
			<div
				class="m-auto w-full scroll-mt-44 space-y-5 outline-none **:scroll-mb-24 {step
					? 'max-w-[680px]'
					: 'max-w-[860px]'}"
				bind:this={root}
				tabindex="-1"
				role="group"
				aria-label={step ? step.question?.text || step.page.name : m.quickFormCheckAnswers()}
			>
				{#if step}
					{@render pageIntro(step.page, steps[index - 1]?.page.urn !== step.page.urn)}
					{#if step.question}
						<p class="mb-2 text-sm font-semibold text-primary-700-300">
							{m.quickFormQuestionProgress({
								current: questions.indexOf(step) + 1,
								total: questions.length
							})}
						</p>
						{#key current}
							<div inert={moving}>
								{@render input({ [step.urn]: step.question }, answer)}
							</div>
						{/key}
					{/if}
				{:else}
					<h2 class="text-2xl font-semibold">{m.quickFormCheckAnswers()}</h2>
					{#each visiblePages as page (page.urn)}
						{@const own = steps.filter((s) => s.page.urn === page.urn && s.question)}
						{#if own.length}
							<section>
								<h3 class="border-b border-surface-200-800 pb-2 font-semibold">{page.name}</h3>
								{#each own as s (s.urn)}
									<button
										type="button"
										class="grid w-full gap-x-6 gap-y-1 border-b border-surface-200-800 py-3 text-left text-sm hover:bg-surface-100-900 sm:grid-cols-[2fr_3fr_auto]"
										data-testid="review-answer"
										onclick={() => edit(s.urn)}
									>
										<span class="text-surface-600-400">{s.question.text}</span>
										{#if isAnswered(s, data)}
											<span class="font-medium whitespace-pre-line wrap-anywhere"
												>{answerText(s, data, m.yes(), m.no())}</span
											>
										{:else if s.question.required === false}
											<span class="text-surface-600-400">{m.skipped()}</span>
										{:else}
											<span class="font-medium text-error-700-300">{m.notAnswered()}</span>
										{/if}
										<i class="fa-solid fa-pen hidden text-primary-500 sm:block" aria-hidden="true"
										></i>
									</button>
								{/each}
							</section>
						{/if}
					{/each}
					{@render reviewEnd?.()}
				{/if}
			</div>
		</div>
		{#if aside}
			<aside
				class="shrink-0 border-t border-surface-200-800 p-5 lg:w-80 lg:border-t-0 lg:border-l lg:p-6"
			>
				{@render aside(!step)}
			</aside>
		{/if}
	</div>
	<div
		class="sticky bottom-0 z-10 flex flex-wrap items-center justify-between gap-3 border-t border-surface-200-800 bg-linear-to-b from-[#fbfcfd] to-[#e9edf2] px-5 py-3.5 sm:px-8 dark:from-[#253041] dark:to-[#1a2330] {route
			.data.featureflags?.chat_mode && !$fullScreen
			? 'pr-24 sm:pr-24'
			: ''}"
	>
		<button
			type="button"
			class="btn border border-surface-300-700 font-semibold enabled:hover:bg-surface-100-900"
			disabled={index === 0 || moving}
			onclick={previous}
		>
			<i class="fa-solid fa-chevron-left mr-1"></i>{m.previous()}
		</button>
		{#if step}
			<p
				class="hidden min-w-0 flex-1 flex-wrap justify-center gap-x-5 gap-y-1 text-[13px] text-surface-600-400 md:flex"
			>
				{#each keyHints as hint (hint)}
					<span>
						{#each hint.split(/\[(.+?)\]/) as part, i (i)}
							{#if i % 2}<kbd
									class="rounded border border-surface-300-700 bg-surface-50-950 px-1.5 py-0.5 font-sans font-semibold"
									>{part}</kbd
								>{:else}{part}{/if}
						{/each}
					</span>
				{/each}
			</p>
			<button
				type="button"
				class="btn preset-filled-primary-500 font-semibold"
				disabled={moving}
				onclick={next}
				data-testid="one-by-one-next"
			>
				{#if editing}
					{m.quickFormBackToAnswers()}
				{:else if step.question?.required === false && !isAnswered(step, data)}
					{m.skip()}
				{:else}
					{m.next()}
				{/if}
				<i class="fa-solid fa-chevron-right ml-1"></i>
			</button>
		{:else}
			{@render submit?.()}
		{/if}
	</div>
</div>
