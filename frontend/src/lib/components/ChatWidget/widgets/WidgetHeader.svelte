<script lang="ts">
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import { m } from '#paraglide/messages.js';
	import type { WidgetHeaderFields } from '../types';
	import { widgetTitle } from './labels';

	interface Props {
		widget: WidgetHeaderFields;
		icon: string;
		// what the badge counts when it is not the query's total; null hides it
		count?: number | null;
		subtitle?: string;
	}

	let { widget, icon, count = widget.total_count, subtitle = '' }: Props = $props();

	const title = $derived(widgetTitle(widget));
</script>

<div class="px-3 py-2">
	<div class="flex items-center justify-between gap-2">
		<div class="flex min-w-0 items-center gap-2 text-xs font-medium text-surface-600-400">
			<i class="{icon} text-violet-500"></i>
			<span class="truncate">{title}</span>
			{#if count !== null}
				<span
					class="rounded-full bg-violet-100 px-1.5 py-0.5 text-[10px] tabular-nums text-violet-700 dark:bg-violet-900 dark:text-violet-200"
				>
					{count}
				</span>
			{/if}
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
	{#if subtitle}
		<div class="mt-0.5 truncate text-[10px] text-surface-500" title={subtitle}>{subtitle}</div>
	{/if}
	{#if widget.filters.length}
		<div class="mt-1 flex flex-wrap gap-1">
			{#each widget.filters as filter}
				<span class="rounded-md bg-surface-100-900 px-1.5 py-0.5 text-[10px] text-surface-600-400">
					{filter}
				</span>
			{/each}
		</div>
	{/if}
</div>
