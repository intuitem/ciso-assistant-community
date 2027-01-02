<script lang="ts">
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import { formatDateOrDateTime } from '#lib/utils/datetime.js';
	import { m } from '#paraglide/messages.js';
	import { getLocale } from '#paraglide/runtime.js';
	import { getIsBusy, sendWidgetQuery } from '../chatStore.svelte';
	import type { TimelineWidget } from '../types';
	import { widgetTitle } from './labels';
	import WidgetHeader from './WidgetHeader.svelte';

	let { widget }: { widget: TimelineWidget } = $props();

	const DAY = 86_400_000;
	const MAX_STACK = 5;
	const DOT = 12; // px: a 10px dot and its gap
	const MORE = 14; // px: the "+3" above a stack cut at MAX_STACK

	const day = (iso: string) => Date.parse(`${iso}T00:00:00Z`);
	const format = (iso: string) => formatDateOrDateTime(iso, getLocale()) ?? iso;

	const span = $derived(Math.max(1, (day(widget.end) - day(widget.today)) / DAY));
	// items due the same day are stacked: one column per date
	const columns = $derived.by(() => {
		const byDate = new Map<string, TimelineWidget['upcoming']['items']>();
		for (const item of widget.upcoming.items) {
			byDate.set(item.date, [...(byDate.get(item.date) ?? []), item]);
		}
		return [...byDate].map(([date, items]) => ({
			date,
			items,
			left: Math.min(100, Math.max(0, ((day(date) - day(widget.today)) / DAY / span) * 100))
		}));
	});
	const stacked = $derived(columns.some((column) => column.items.length > MAX_STACK));
	const height = $derived(
		Math.max(1, ...columns.map((column) => Math.min(MAX_STACK, column.items.length))) * DOT +
			(stacked ? MORE : 0)
	);
	const hiddenLate = $derived(widget.overdue.count - widget.overdue.items.length);
	// the payload carries the nearest dates only: the rest is counted, not drawn
	const hiddenUpcoming = $derived(widget.upcoming.count - widget.upcoming.items.length);
	// the day whose full list is open under the axis: a stack shows MAX_STACK dots
	let openDate = $state<string | null>(null);
	const openDay = $derived(columns.find((column) => column.date === openDate));
	const busy = $derived(getIsBusy());
	const drillsToOverdue = $derived(
		widget.overdue_drill &&
			typeof widget.query.model === 'string' &&
			widget.query.date_filter !== 'overdue' &&
			widget.overdue.count > 0
	);

	function showOverdue() {
		sendWidgetQuery(`${widgetTitle(widget)} (${m.overdue()})`, {
			...widget.query,
			date_filter: 'overdue'
		});
	}
</script>

<div
	class="mt-2 w-[26rem] max-w-full overflow-hidden rounded-xl border border-surface-200-800 bg-surface-50-950 shadow-sm"
	data-testid="chat-widget-timeline"
>
	<WidgetHeader {widget} icon="fa-solid fa-calendar-day" count={null} />

	<!-- the two figures, each with its mark: late is a state, so it has a label and an icon -->
	<div class="flex gap-4 border-t border-surface-200-800 px-3 py-2">
		<!-- asked what is due, the late ones are one click away: the same query, overdue -->
		{#snippet late()}
			<div class="flex items-center gap-1.5 text-[10px] text-surface-600-400">
				<i class="fa-solid fa-triangle-exclamation text-red-600 dark:text-red-400"></i>
				{m.overdue()}
				{#if drillsToOverdue}
					<i class="fa-solid fa-chevron-right text-[8px] text-violet-600 dark:text-violet-300"></i>
				{/if}
			</div>
			<div class="text-2xl font-semibold leading-tight tabular-nums text-surface-900-100">
				{widget.overdue.count}
			</div>
		{/snippet}
		{#if drillsToOverdue}
			<button
				type="button"
				disabled={busy}
				onclick={showOverdue}
				class="-mx-1.5 -my-0.5 rounded-md px-1.5 py-0.5 text-left transition-colors hover:bg-surface-100-900 disabled:cursor-default disabled:hover:bg-transparent"
				data-testid="chat-widget-timeline-overdue"
			>
				{@render late()}
			</button>
		{:else}
			<div data-testid="chat-widget-timeline-overdue">
				{@render late()}
			</div>
		{/if}
		<div>
			<div class="flex items-center gap-1.5 text-[10px] text-surface-600-400">
				<span class="inline-block h-2 w-2 rounded-full bg-violet-500 dark:bg-violet-400"></span>
				{m.upcoming()}
			</div>
			<div class="text-2xl font-semibold leading-tight tabular-nums text-surface-900-100">
				{widget.upcoming.count}
			</div>
		</div>
	</div>

	<!-- Late dates would stretch the axis over years: they are gathered left of
	     today in date order, and only the days ahead are drawn to scale. -->
	<div class="flex items-end border-t border-surface-200-800 px-3 pb-1 pt-3">
		<div class="flex w-[30%] shrink-0 flex-wrap content-end justify-end gap-0.5 pr-2">
			{#if hiddenLate > 0}
				<span class="mr-auto self-center text-[10px] text-surface-500">
					{m.chatWidgetMoreItems({ count: hiddenLate })}
				</span>
			{/if}
			{#each widget.overdue.items as item (item.id)}
				{@const tip = `${item.name} · ${format(item.date)}`}
				{#if item.url}
					<Anchor
						href={item.url}
						label={tip}
						title={tip}
						class="block h-2.5 w-2.5 rounded-full bg-red-600 hover:ring-2 hover:ring-red-300 dark:bg-red-400"
					></Anchor>
				{:else}
					<span class="block h-2.5 w-2.5 rounded-full bg-red-600 dark:bg-red-400" title={tip}
					></span>
				{/if}
			{/each}
		</div>
		<div
			class="relative min-w-0 flex-1 border-l-2 border-surface-950-50"
			style="height: {height + 6}px"
		>
			{#each columns as column (column.date)}
				<div
					class="absolute bottom-0 flex -translate-x-1/2 rtl:translate-x-1/2 flex-col-reverse items-center gap-0.5"
					style="inset-inline-start: {column.left}%"
				>
					{#each column.items.slice(0, MAX_STACK) as item (item.id)}
						{@const tip = `${item.name} · ${format(item.date)}`}
						{#if item.url}
							<Anchor
								href={item.url}
								label={tip}
								title={tip}
								class="block h-2.5 w-2.5 rounded-full bg-violet-500 ring-2 ring-surface-50-950 hover:ring-violet-300 dark:bg-violet-400"
							></Anchor>
						{:else}
							<span
								class="block h-2.5 w-2.5 rounded-full bg-violet-500 ring-2 ring-surface-50-950 dark:bg-violet-400"
								title={tip}
							></span>
						{/if}
					{/each}
					{#if column.items.length > MAX_STACK}
						<button
							type="button"
							aria-expanded={openDate === column.date}
							aria-label="{format(column.date)} · {m.chatWidgetMoreItems({
								count: column.items.length - MAX_STACK
							})}"
							onclick={() => (openDate = openDate === column.date ? null : column.date)}
							class="rounded px-0.5 text-[10px] leading-3 tabular-nums text-violet-600 hover:bg-surface-100-900 dark:text-violet-300"
							data-testid="chat-widget-timeline-more"
						>
							+{column.items.length - MAX_STACK}
						</button>
					{/if}
				</div>
			{/each}
		</div>
	</div>
	<div class="flex items-start px-3 pb-2 text-[10px] text-surface-500">
		<div class="w-[30%] shrink-0 pr-2 text-right">{m.overdue()}</div>
		<div class="flex min-w-0 flex-1 justify-between border-t border-surface-300-700 pt-0.5">
			<span class="-ml-px pl-1 font-medium text-surface-800-200">
				{m.today()} · {format(widget.today)}
			</span>
			<span>
				{#if hiddenUpcoming > 0}
					{m.chatWidgetMoreItems({ count: hiddenUpcoming })} ·
				{/if}
				{format(widget.end)}
			</span>
		</div>
	</div>
	{#if openDay}
		<div
			class="border-t border-surface-200-800 px-3 py-2 text-xs"
			data-testid="chat-widget-timeline-day"
		>
			<div class="text-[10px] text-surface-500">
				{format(openDay.date)} · {openDay.items.length}
			</div>
			<ul class="mt-1 max-h-32 space-y-0.5 overflow-auto">
				{#each openDay.items as item (item.id)}
					<li class="truncate">
						{#if item.url}
							<Anchor
								href={item.url}
								label={item.name}
								class="text-violet-600 hover:underline dark:text-violet-300"
							>
								{item.name}
							</Anchor>
						{:else}
							{item.name}
						{/if}
					</li>
				{/each}
			</ul>
		</div>
	{/if}
</div>
