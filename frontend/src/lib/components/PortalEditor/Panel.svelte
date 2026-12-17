<script lang="ts">
	import type { Snippet } from 'svelte';

	let { title, count, children }: { title: string; count?: number; children: Snippet } = $props();
</script>

<!-- Same card as a group in the editor. No overflow-hidden: it would cut the dropdowns. -->
<section class="rounded-xl border border-surface-300-700 bg-white shadow-md dark:bg-surface-950">
	<h2
		class="flex items-center gap-3 rounded-t-xl border-b border-surface-300-700 bg-primary-500/10 px-6 py-3 font-bold dark:bg-primary-500/20"
	>
		{title}
		{#if count !== undefined}
			<span
				class="rounded-full bg-primary-500/15 px-2 py-0.5 text-xs font-semibold tabular-nums text-primary-700-300"
				>{count}</span
			>
		{/if}
	</h2>
	{@render children()}
</section>
