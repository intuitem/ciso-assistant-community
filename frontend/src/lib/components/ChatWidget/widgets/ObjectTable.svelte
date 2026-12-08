<script lang="ts">
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import { m } from '#paraglide/messages.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { getIsTyping, sendWidgetQuery } from '../chatStore.svelte';
	import type { ObjectTableWidget } from '../types';
	import { pageQuery } from './drill';
	import { valueLabel, widgetTitle } from './labels';
	import WidgetHeader from './WidgetHeader.svelte';

	let { widget }: { widget: ObjectTableWidget } = $props();

	const busy = $derived(getIsTyping());

	function goToPage(page: number) {
		const query = pageQuery(widget.query, page);
		if (!query) return;
		sendWidgetQuery(
			`${widgetTitle(widget)} (${m.chatWidgetPage({ page, totalPages: widget.total_pages })})`,
			query
		);
	}
</script>

<div
	class="mt-2 overflow-hidden rounded-xl border border-surface-200-800 bg-surface-50-950 shadow-sm"
	data-testid="chat-widget-object-table"
>
	<WidgetHeader {widget} icon="fa-solid fa-table-list" />
	<div class="max-h-72 overflow-auto border-t border-surface-200-800">
		<table class="w-full text-left text-xs">
			<thead class="sticky top-0 bg-surface-100-900 text-[10px] uppercase text-surface-500">
				<tr>
					<th class="px-3 py-1.5 font-medium">{m.name()}</th>
					{#each widget.columns as column}
						<th class="whitespace-nowrap px-3 py-1.5 font-medium">{safeTranslate(column)}</th>
					{/each}
				</tr>
			</thead>
			<tbody class="divide-y divide-surface-200-800 text-surface-800-200">
				{#each widget.rows as row, index (row.id || index)}
					<tr class="hover:bg-surface-100-900">
						<td class="min-w-44 px-3 py-1.5">
							{#if row.ref_id}
								<div class="text-[10px] text-surface-500">{row.ref_id}</div>
							{/if}
							{#if row.url}
								<Anchor
									href={row.url}
									label={row.name}
									title={row.name}
									class="line-clamp-2 font-medium text-violet-600 hover:underline dark:text-violet-300"
								>
									{row.name}
								</Anchor>
							{:else}
								<span class="line-clamp-2 font-medium" title={row.name}>{row.name}</span>
							{/if}
						</td>
						{#each row.cells as cell, column}
							<td class="whitespace-nowrap px-3 py-1.5 text-surface-600-400">
								{cell ? valueLabel(widget.columns[column], cell) : '--'}
							</td>
						{/each}
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
	{#if widget.total_pages > 1}
		<div
			class="flex items-center justify-between gap-2 border-t border-surface-200-800 px-3 py-1.5 text-[10px] text-surface-500"
		>
			<span>{m.chatWidgetPage({ page: widget.page, totalPages: widget.total_pages })}</span>
			{#if pageQuery(widget.query, 1)}
				<span class="flex gap-1">
					{#each [{ to: widget.page - 1, label: m.previous(), icon: 'fa-chevron-left' }, { to: widget.page + 1, label: m.next(), icon: 'fa-chevron-right' }] as step}
						<button
							type="button"
							title={step.label}
							aria-label={step.label}
							disabled={busy || step.to < 1 || step.to > widget.total_pages}
							onclick={() => goToPage(step.to)}
							class="rounded-md px-1.5 py-0.5 text-violet-600 transition-colors hover:bg-surface-100-900 disabled:cursor-default disabled:text-surface-400-600 disabled:hover:bg-transparent dark:text-violet-300"
							data-testid="chat-widget-page-{step.to < widget.page ? 'previous' : 'next'}"
						>
							<i class="fa-solid {step.icon}"></i>
						</button>
					{/each}
				</span>
			{/if}
		</div>
	{/if}
</div>
