<script lang="ts">
	import type { Snippet } from 'svelte';
	import { m } from '#paraglide/messages.js';

	interface Item {
		id: string;
		ref: string;
		title: string;
		rows: { urn?: string; text: string; answer: string; required: boolean }[];
		missing: { urn?: string; text: string }[];
		owesEvidence: boolean;
		evidences: string[];
		details: { label: string; value: string }[];
	}

	interface Props {
		groups: { id: string; title: string; answered: number; total: number; items: Item[] }[];
		readOnly: boolean;
		unsaved: number;
		submitting: boolean;
		onOpen: (id: string, anchor?: string) => void;
		onSubmit: () => void;
		receipt?: Snippet;
	}

	let { groups, readOnly, unsaved, submitting, onOpen, onSubmit, receipt }: Props = $props();

	const SHOWN = 5;
	let showAll = $state(false);

	const items = $derived(groups.flatMap((group) => group.items));
	const owing = $derived(items.filter((item) => item.owesEvidence));
	const missing = $derived(
		items.flatMap((item) => item.missing.map((question) => ({ item, ...question })))
	);
	const blocked = $derived(owing.length > 0 || unsaved > 0);
	const hint = $derived(
		unsaved
			? m.unsavedBlocksSubmission()
			: owing.length
				? m.addMissingEvidenceToSubmit()
				: m.afterSubmissionHint()
	);
</script>

<div class="flex flex-col gap-6" data-testid="review-view">
	{#if readOnly}
		{@render receipt?.()}
	{:else}
		<section class="card border border-surface-200-800 p-5 space-y-3">
			<h2 class="text-xl font-semibold">{m.checkAnswersBeforeSubmission()}</h2>
			{#if owing.length}
				<div class="rounded-md preset-tonal-error p-4" data-testid="submit-missing-evidence-list">
					<h3 class="font-semibold">{m.missingEvidenceBeforeSubmission()}</h3>
					<ul class="mt-1 space-y-1">
						{#each owing as item (item.id)}
							<li>
								<button
									type="button"
									class="text-left underline underline-offset-2"
									onclick={() => onOpen(item.id, 'requirement-evidence')}>{item.title}</button
								>
							</li>
						{/each}
					</ul>
				</div>
			{/if}
			{#if missing.length}
				<div class="rounded-md preset-tonal-warning p-4" data-testid="unanswered-list">
					<h3 class="font-semibold">{m.unansweredRequiredQuestions({ count: missing.length })}</h3>
					<ul class="mt-1 space-y-1">
						{#each showAll ? missing : missing.slice(0, SHOWN) as { item, urn, text } (item.id + urn)}
							<li>
								<button
									type="button"
									class="text-left underline underline-offset-2"
									onclick={() => onOpen(item.id, urn)}
									>{item.ref && urn ? `${item.ref} ` : ''}{text}</button
								>
							</li>
						{/each}
					</ul>
					{#if missing.length > SHOWN && !showAll}
						<button
							type="button"
							class="btn btn-sm preset-tonal-surface mt-2"
							onclick={() => (showAll = true)}>{m.showAllCount({ count: missing.length })}</button
						>
					{/if}
				</div>
			{/if}
			{#if !owing.length && !missing.length}
				<p class="rounded-md preset-tonal-success p-4 font-semibold">
					<i class="fa-solid fa-check mr-2"></i>{m.nothingRequiredMissing()}
				</p>
			{/if}
		</section>
	{/if}

	{#each groups as group (group.id)}
		<section>
			<h3
				class="flex items-baseline justify-between gap-4 border-b border-surface-300-700 pb-2 font-semibold"
			>
				<span>{group.title}</span>
				<span class="text-sm font-normal text-surface-600-400 tabular-nums"
					>{group.answered}/{group.total}</span
				>
			</h3>
			{#each group.items as item (item.id)}
				<div class="border-b border-surface-200-800 py-3">
					<div class="flex items-baseline justify-between gap-4">
						<h4 class="text-sm text-surface-600-400">{item.title}</h4>
						<button
							type="button"
							class="text-sm font-medium text-primary-700-300 hover:underline"
							aria-label="{readOnly ? m.open() : m.edit()}: {item.title}"
							onclick={() => onOpen(item.id)}>{readOnly ? m.open() : m.edit()}</button
						>
					</div>
					<dl class="mt-1 space-y-2">
						{#each item.rows as row (row.urn)}
							<div class="grid gap-x-6 sm:grid-cols-2">
								<dt class="whitespace-pre-line">{row.text}</dt>
								<dd class="whitespace-pre-line break-words">
									{#if row.answer}
										<span class="font-semibold">{row.answer}</span>
									{:else}
										<span class={row.required ? 'text-warning-700-300' : 'text-surface-600-400'}
											>{m.notAnswered()}{row.required ? '' : ` (${m.optional()})`}</span
										>
									{/if}
								</dd>
							</div>
						{/each}
						{#each item.details as detail (detail.label)}
							<div class="grid gap-x-6 text-sm sm:grid-cols-2">
								<dt class="text-surface-600-400">{detail.label}</dt>
								<dd class="whitespace-pre-line break-words">{detail.value}</dd>
							</div>
						{/each}
						{#if item.evidences.length || item.owesEvidence}
							<div class="grid gap-x-6 text-sm sm:grid-cols-2">
								<dt class="text-surface-600-400">{m.evidence()}</dt>
								<dd>
									{#each item.evidences as evidence}
										<p><i class="fa-solid fa-file-lines mr-2"></i><bdi>{evidence}</bdi></p>
									{/each}
									{#if item.owesEvidence}
										<p class="font-semibold text-error-700-300">{m.evidenceRequired()}</p>
									{/if}
								</dd>
							</div>
						{/if}
					</dl>
				</div>
			{/each}
		</section>
	{/each}

	{#if !readOnly}
		<div
			class="sticky bottom-0 -mx-6 -mb-4 flex flex-wrap items-center justify-end gap-x-4 gap-y-2 rounded-b-lg border-t border-surface-300-700 bg-surface-50-950 px-6 py-3"
		>
			<p class="flex-1 basis-64 text-sm text-surface-600-400">{hint}</p>
			<button
				type="button"
				class="btn preset-filled-primary-500 max-sm:w-full"
				disabled={blocked || submitting}
				onclick={onSubmit}
				data-testid="submit-assignment-confirm"
			>
				<i class="fa-solid {submitting ? 'fa-spinner fa-spin' : 'fa-paper-plane'} mr-2"></i>
				{missing.length ? m.submitWithUnanswered({ count: missing.length }) : m.submitForReview()}
			</button>
		</div>
	{/if}
</div>
