<script lang="ts">
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import { m } from '#paraglide/messages.js';
	import type { StatWidget } from '../types';
	import { widgetTitle } from './labels';

	let { widget }: { widget: StatWidget } = $props();

	const title = $derived(widgetTitle(widget));
</script>

<div
	class="mt-2 w-80 max-w-full rounded-xl border border-surface-200-800 bg-surface-50-950 px-3 py-2.5 shadow-sm"
	data-testid="chat-widget-stat"
>
	<div class="flex items-end justify-between gap-3">
		<div class="min-w-0">
			<div class="text-5xl font-semibold leading-none tabular-nums text-surface-900-100">
				{widget.total_count}
			</div>
			<div class="mt-1.5 truncate text-xs text-surface-600-400">{title}</div>
		</div>
		{#if widget.list_url}
			<Anchor
				href={widget.list_url}
				label={title}
				class="shrink-0 text-[11px] text-violet-600 hover:underline dark:text-violet-300"
			>
				{m.viewAll()}
			</Anchor>
		{/if}
	</div>
	{#if widget.filters.length}
		<div class="mt-1.5 flex flex-wrap gap-1">
			{#each widget.filters as filter}
				<span class="rounded-md bg-surface-100-900 px-1.5 py-0.5 text-[10px] text-surface-600-400">
					{filter}
				</span>
			{/each}
		</div>
	{/if}
</div>
