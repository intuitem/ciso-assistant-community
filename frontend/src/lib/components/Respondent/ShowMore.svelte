<script lang="ts">
	import type { Snippet } from 'svelte';
	import { m } from '#paraglide/messages.js';

	let { children }: { children: Snippet } = $props();

	const COLLAPSED_HEIGHT = 72;
	let expanded = $state(false);
	let height = $state(0);
	const long = $derived(height > COLLAPSED_HEIGHT * 1.5);
</script>

<div class="overflow-hidden" style:max-height={long && !expanded ? `${COLLAPSED_HEIGHT}px` : null}>
	<div bind:clientHeight={height}>{@render children()}</div>
</div>
{#if long}
	<button
		type="button"
		class="mt-1 text-sm font-medium text-primary-700-300 hover:underline"
		aria-expanded={expanded}
		onclick={() => (expanded = !expanded)}
	>
		{expanded ? m.showLess() : m.showMore()}
	</button>
{/if}
