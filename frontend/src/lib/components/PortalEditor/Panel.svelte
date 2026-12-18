<script lang="ts">
	import type { Snippet } from 'svelte';

	let {
		title,
		count,
		actions,
		children
	}: { title: string; count?: number; actions?: Snippet; children: Snippet } = $props();
</script>

<!-- Same card as a group in the editor. No overflow-hidden: it would cut the dropdowns. -->
<section class="rounded-xl border border-surface-300-700 bg-white shadow-md dark:bg-surface-950">
	<div
		class="flex flex-wrap items-center justify-between gap-2 rounded-t-xl border-b border-surface-300-700 bg-primary-500/10 px-6 py-3 dark:bg-primary-500/20"
	>
		<h2 class="flex items-center gap-3 font-bold">
			{title}
			{#if count !== undefined}
				<span
					class="rounded-full bg-primary-500/15 px-2 py-0.5 text-xs font-semibold tabular-nums text-primary-700-300"
					>{count}</span
				>
			{/if}
		</h2>
		{#if actions}<div class="flex flex-wrap gap-2">{@render actions()}</div>{/if}
	</div>
	{@render children()}
</section>
