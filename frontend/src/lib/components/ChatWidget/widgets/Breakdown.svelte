<script lang="ts">
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { getIsTyping, sendWidgetQuery } from '../chatStore.svelte';
	import type { BreakdownWidget } from '../types';
	import { drillQuery } from './drill';
	import { valueLabel, widgetTitle } from './labels';
	import WidgetHeader from './WidgetHeader.svelte';

	let { widget }: { widget: BreakdownWidget } = $props();

	let selectedField = $state<string | null>(null);

	const series = $derived(
		widget.series.find((entry) => entry.field === selectedField) ?? widget.series[0]
	);
	// bars share one baseline and one scale: the longest is the largest count
	const max = $derived(Math.max(...series.items.map((item) => item.count), 1));
	const total = $derived(
		widget.total_count || series.items.reduce((sum, item) => sum + item.count, 0)
	);
	const share = (count: number) => (total > 0 ? Math.round((count / total) * 100) : 0);
	const busy = $derived(getIsTyping());

	function drill(item: BreakdownWidget['series'][number]['items'][number]) {
		const query = drillQuery(widget.query, item.filter);
		if (!query) return;
		sendWidgetQuery(
			`${widgetTitle(widget)} (${safeTranslate(series.field)}: ${valueLabel(series.field, item.label)})`,
			query
		);
	}
</script>

{#snippet bar(item: BreakdownWidget['series'][number]['items'][number], label: string)}
	<div class="flex items-baseline justify-between gap-2 text-xs">
		<span class="truncate text-surface-800-200">{label}</span>
		<span class="shrink-0 tabular-nums text-surface-800-200">
			{item.count}
			<span class="ml-1 text-[10px] text-surface-500">{share(item.count)}%</span>
		</span>
	</div>
	<div class="mt-1 h-2">
		<div
			class="h-full min-w-1 rounded-r bg-violet-500 dark:bg-violet-400"
			style="width: {(item.count / max) * 100}%"
		></div>
	</div>
{/snippet}

<div
	class="mt-2 w-80 max-w-full overflow-hidden rounded-xl border border-surface-200-800 bg-surface-50-950 shadow-sm"
	data-testid="chat-widget-breakdown"
>
	<WidgetHeader {widget} icon="fa-solid fa-chart-simple" />
	{#if widget.series.length > 1}
		<div class="flex gap-1 overflow-x-auto border-t border-surface-200-800 px-3 py-1.5">
			{#each widget.series as entry}
				{@const active = entry.field === series.field}
				<button
					type="button"
					aria-pressed={active}
					onclick={() => (selectedField = entry.field)}
					class="shrink-0 whitespace-nowrap rounded-md px-2 py-0.5 text-[11px] transition-colors
						{active
						? 'bg-violet-100 font-medium text-violet-700 dark:bg-violet-900 dark:text-violet-200'
						: 'text-surface-600-400 hover:bg-surface-100-900'}"
				>
					{safeTranslate(entry.field)}
				</button>
			{/each}
		</div>
	{/if}
	<!-- Ranked bars, one hue: the name and the figure are text, the bar only carries magnitude.
	     A bar that can narrow the query is a button: it answers with the rows behind it. -->
	<ul class="border-t border-surface-200-800 px-1.5 py-1.5">
		{#each series.items as item (item.label)}
			{@const label = valueLabel(series.field, item.label)}
			{@const tip = `${label}: ${item.count} (${share(item.count)}%)`}
			<li>
				{#if drillQuery(widget.query, item.filter)}
					<button
						type="button"
						title={tip}
						disabled={busy}
						onclick={() => drill(item)}
						class="block w-full rounded-md px-1.5 py-1 text-left transition-colors hover:bg-surface-100-900 focus-visible:bg-surface-100-900 disabled:cursor-default disabled:hover:bg-transparent"
						data-testid="chat-widget-breakdown-bar"
					>
						{@render bar(item, label)}
					</button>
				{:else}
					<div class="px-1.5 py-1" title={tip}>
						{@render bar(item, label)}
					</div>
				{/if}
			</li>
		{/each}
	</ul>
</div>
