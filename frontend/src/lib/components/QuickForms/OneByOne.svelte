<script lang="ts">
	import { tick, untrack, type Snippet } from 'svelte';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import { m } from '#paraglide/messages.js';
	import { answerText, buildSteps, completesQuestion, isAnswered } from './form-steps';

	interface Props {
		pages: any[];
		answers: Record<string, any>;
		attachments?: Record<string, any[]>;
		references?: Record<string, any[]>;
		/** Resolves to whether the answer was stored. */
		save: (urn: string, value: unknown) => Promise<boolean>;
		pageIntro: Snippet<[any]>;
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
	const steps = $derived(buildSteps(pages, answers));
	let current = $state(untrack(() => steps.find((s) => !isAnswered(s, data))?.urn ?? REVIEW));
	const index = $derived(steps.findIndex((s) => s.urn === current));
	const step = $derived(steps[index]);
	const questions = $derived(steps.filter((s) => s.question));
	const choiceKeys = $derived(
		!!step?.question &&
			['unique_choice', 'multiple_choice', 'boolean'].includes(step.question.type) &&
			step.question.config?.widget !== 'slider'
	);

	const keyHints = $derived([
		...(choiceKeys ? [m.quickFormKeysChoose()] : []),
		m.quickFormKeysContinue(),
		...(step?.question?.type === 'text' ? [m.quickFormKeysNewLine()] : [])
	]);

	let root: HTMLElement;
	let editing = $state(false);
	let moving = $state(false);
	let pending: Promise<boolean> | null = null;
	let unsaved: [string, unknown] | null = null;

	async function goTo(target: () => string | undefined) {
		if (moving) return;
		moving = true;
		// Text is saved when its field loses focus.
		(document.activeElement as HTMLElement | null)?.blur();
		if (!pending && unsaved) store(...unsaved);
		const saved = (await pending) ?? true;
		pending = null;
		if (saved) {
			current = target() ?? REVIEW;
			if (current === REVIEW) editing = false;
			await tick();
			const field = root.querySelector<HTMLElement>(
				'textarea, input[type="number"], input[type="date"], input[type="range"]'
			);
			(field ?? root).focus();
		}
		moving = false;
	}

	const next = () =>
		goTo(() => {
			const following = steps[index + 1];
			const followUp =
				following?.question?.depends_on?.question === current && !isAnswered(following, data);
			return editing && !followUp ? REVIEW : following?.urn;
		});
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
		if (!step || e.defaultPrevented || e.isComposing || e.repeat) return;
		if (e.metaKey || e.ctrlKey || e.altKey) return;
		if (target !== document.body && !root.contains(target)) return;
		const field = target.matches('input, textarea');
		if (e.key === 'Enter') {
			if (e.shiftKey || target.matches('input[type="text"], input[type="file"]')) return;
			const control = target.closest<HTMLElement>('button, a, summary');
			const ticking =
				control?.matches('[name="question"]') && step.question?.type === 'multiple_choice';
			if (control && !ticking) return;
			e.preventDefault();
			next();
		} else if (e.key === 'ArrowLeft' && !field && index > 0) {
			e.preventDefault();
			previous();
		} else if (choiceKeys && /^[0-9]$/.test(e.key)) {
			const choices = root.querySelectorAll<HTMLElement>('button[name="question"]');
			choices[(Number(e.key) + 9) % 10]?.click();
		}
	}
</script>

<svelte:window {onkeydown} />

<div class="space-y-4" data-testid="one-by-one">
	<ol class="flex gap-3 overflow-x-auto">
		{#each pages as page (page.urn)}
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
						{#if !own.length}<span class="h-1"></span>{/if}
						{#each own as s (s.urn)}
							<span
								class="h-1 flex-1 rounded-full {isAnswered(s, data)
									? 'bg-primary-500'
									: 'bg-surface-300-700'}"
							></span>
						{/each}
					</span>
					<span
						class="mt-1.5 flex justify-between gap-2 {active
							? 'font-semibold'
							: 'text-surface-600-400'}"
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

	<div class="grid items-start gap-4 {aside ? 'lg:grid-cols-[minmax(0,1fr)_18rem]' : ''}">
		<div class="card bg-surface-50-950 shadow-sm">
			<div
				class="scroll-mt-44 space-y-5 p-5 outline-none sm:p-8"
				bind:this={root}
				tabindex="-1"
				role="group"
				aria-label={step ? step.question?.text || step.page.name : m.quickFormCheckAnswers()}
			>
				{#if step}
					{@render pageIntro(step.page)}
					{#if step.question}
						<p class="text-sm text-surface-600-400">
							{m.quickFormQuestionProgress({
								current: questions.indexOf(step) + 1,
								total: questions.length
							})}
						</p>
						{#key current}
							{@render input({ [step.urn]: step.question }, answer)}
						{/key}
						{#if step.question.type === 'multiple_choice'}
							<p class="text-sm text-surface-600-400">{m.quickFormSelectAll()}</p>
						{/if}
					{/if}
				{:else}
					<h2 class="text-2xl font-semibold">{m.quickFormCheckAnswers()}</h2>
					{#each pages as page (page.urn)}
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
											<span class="font-medium text-error-600-400">{m.notAnswered()}</span>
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

			<div
				class="flex flex-wrap items-center justify-between gap-3 border-t border-surface-200-800 px-5 py-4 sm:px-8"
			>
				<button
					type="button"
					class="btn preset-outlined-surface-500 enabled:hover:bg-surface-200-800"
					disabled={index === 0 || moving}
					onclick={previous}
				>
					<i class="fa-solid fa-chevron-left mr-1"></i>{m.previous()}
				</button>
				{#if step}
					<p class="hidden text-xs text-surface-600-400 md:block">
						{keyHints.join(' · ')}
					</p>
					<button
						type="button"
						class="btn preset-filled-primary-500"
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
		{#if aside}
			<aside class="space-y-4 lg:sticky lg:top-44">{@render aside(!step)}</aside>
		{/if}
	</div>
</div>
