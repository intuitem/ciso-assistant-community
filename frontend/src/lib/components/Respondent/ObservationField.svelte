<script lang="ts">
	import { untrack } from 'svelte';
	import MarkdownRenderer from '#lib/components/MarkdownRenderer.svelte';
	import { m } from '#paraglide/messages.js';

	interface Props {
		id: string;
		value: string;
		disabled?: boolean;
		placeholder?: string;
		onSave: (value: string) => void;
	}

	let { id, value, disabled = false, placeholder = '', onSave }: Props = $props();

	let text = $state(untrack(() => value));
	let known = untrack(() => value);

	$effect(() => {
		if (untrack(() => text) === known) text = value;
		known = value;
	});
</script>

{#if !disabled}
	<textarea
		{id}
		class="input w-full min-h-20 max-h-96 resize-y [field-sizing:content] placeholder:text-surface-500"
		{placeholder}
		bind:value={text}
		onblur={() => {
			if (text !== value) onSave(text);
		}}
	></textarea>
{:else if value}
	<div class="prose prose-sm max-w-none rounded-md border border-surface-200-800 p-3">
		<MarkdownRenderer content={value} />
	</div>
{:else}
	<p class="text-sm italic text-surface-600-400">{m.noObservation()}</p>
{/if}
