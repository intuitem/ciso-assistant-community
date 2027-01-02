<script lang="ts">
	import { enhance } from '$app/forms';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import MarkdownRenderer from '#lib/components/MarkdownRenderer.svelte';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import type { LibraryForm } from '#lib/utils/quickForms.js';
	import { m } from '#paraglide/messages.js';

	interface Props {
		/** `library` is the stored library to load. */
		forms: (LibraryForm & { library: string })[];
	}

	let { forms }: Props = $props();

	let loading = $state('');
</script>

<section
	class="mt-6 rounded-lg border border-surface-200-800 bg-surface-50-950 p-4 shadow-sm"
	data-testid="available-forms"
>
	<h2 class="mb-2 font-semibold">{m.moreFormsToAdd()}</h2>
	<ul class="divide-y divide-surface-200-800">
		{#each forms as form, i (i)}
			<li class="flex items-start justify-between gap-4 py-3 text-sm">
				<div class="min-w-0 space-y-0.5">
					<Anchor
						href="/stored-libraries/{form.library}"
						label={form.name}
						class="anchor font-medium">{form.name}</Anchor
					>
					{#if form.guide.use_when}
						<p>{form.guide.use_when}</p>
					{:else}
						<MarkdownRenderer content={form.description ?? ''} />
					{/if}
					<p class="text-xs text-surface-600-400">
						{m.formEffects()}: {form.guide.effects
							.map(({ label }) => safeTranslate(label))
							.join(', ') || m.formEffectsNone()}
					</p>
				</div>
				<form
					method="POST"
					action="?/loadLibrary"
					use:enhance={() => {
						loading = form.library;
						return async ({ update }) => {
							await update();
							loading = '';
						};
					}}
				>
					<input type="hidden" name="library" value={form.library} />
					<button
						class="btn btn-sm preset-filled-primary-500"
						disabled={loading !== ''}
						aria-label="{m.add()}: {form.name}"
					>
						<i class="fa-solid {loading === form.library ? 'fa-spinner fa-spin' : 'fa-plus'} mr-2"
						></i>{m.add()}
					</button>
				</form>
			</li>
		{/each}
	</ul>
</section>
