<script lang="ts">
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import MarkdownRenderer from '#lib/components/MarkdownRenderer.svelte';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import type { FormGuide } from '#lib/utils/quickForms.js';
	import { m } from '#paraglide/messages.js';

	interface Props {
		guide: FormGuide;
		/** Said in place of a missing "Use it when". */
		description?: string | null;
	}

	let { guide, description = null }: Props = $props();

	const about = $derived(guide.use_when || description);
</script>

<div
	class="grid gap-x-8 gap-y-4 rounded-lg border border-surface-200-800 bg-surface-50-950 p-4 text-sm {about
		? 'md:grid-cols-2'
		: ''}"
	data-testid="form-guide"
>
	{#if about}
		<div>
			<h3 class="mb-1 font-semibold">{guide.use_when ? m.useItWhen() : m.description()}</h3>
			{#if guide.use_when}
				<p class="whitespace-pre-line">{about}</p>
			{:else}
				<MarkdownRenderer content={about} />
			{/if}
		</div>
	{/if}
	<div>
		<h3 class="mb-1 font-semibold">
			{guide.effects.length ? m.whatTheFormDoesOnceAccepted() : m.whatTheFormDoes()}
		</h3>
		{#if guide.effects.length}
			<ul class="list-disc space-y-1 pl-5">
				{#each guide.effects as effect (effect.text)}
					<li>{safeTranslate(effect.text)}</li>
				{/each}
			</ul>
		{:else}
			<p>{m.effectRequestOnly()}</p>
		{/if}
	</div>
	{#if guide.similar?.length}
		<div class="border-t border-surface-200-800 pt-3 md:col-span-full">
			<h3 class="mb-1 font-semibold">{m.similarForms()}</h3>
			<ul class="space-y-1">
				{#each guide.similar as form (form.id)}
					<li>
						<Anchor href="/quick-forms/{form.id}" label={form.name} class="anchor"
							>{form.name}</Anchor
						>
						{#if form.use_when}
							<p class="text-surface-600-400">{form.use_when}</p>
						{/if}
					</li>
				{/each}
			</ul>
		</div>
	{/if}
</div>
