<script lang="ts">
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import { complianceResultColorMap } from '#lib/utils/constants.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { m } from '#paraglide/messages.js';
	import type { AuditCardWidget } from '../types';
	import WidgetHeader from './WidgetHeader.svelte';

	type Audit = AuditCardWidget['audits'][number];

	let { widget }: { widget: AuditCardWidget } = $props();

	// reading order of the bar: what is done first, what is left last
	const ORDER = ['compliant', 'partially_compliant', 'non_compliant', 'not_applicable'];
	const rank = (result: string) => {
		const index = ORDER.indexOf(result);
		return index === -1 ? ORDER.length : index;
	};

	const segments = (audit: Audit) =>
		audit.results
			.filter((entry) => entry.count > 0)
			.sort((a, b) => rank(a.result) - rank(b.result));
	const total = (audit: Audit) => audit.results.reduce((sum, entry) => sum + entry.count, 0);
	const score = (value: number) => (Number.isInteger(value) ? value : value.toFixed(1));
</script>

<div
	class="mt-2 w-[26rem] max-w-full overflow-hidden rounded-xl border border-surface-200-800 bg-surface-50-950 shadow-sm"
	data-testid="chat-widget-audit-card"
>
	{#if widget.list_url}
		<WidgetHeader {widget} icon="fa-solid fa-clipboard-check" />
	{/if}
	{#each widget.audits as audit, index (audit.id || index)}
		{@const parts = segments(audit)}
		{@const all = total(audit)}
		<div
			class="px-3 py-2.5 {index > 0 || widget.list_url ? 'border-t border-surface-200-800' : ''}"
		>
			<div class="flex items-start justify-between gap-3">
				<div class="min-w-0">
					{#if audit.url}
						<Anchor
							href={audit.url}
							label={audit.name}
							title={audit.name}
							class="line-clamp-2 text-sm font-medium text-violet-600 hover:underline dark:text-violet-300"
						>
							{audit.name}
						</Anchor>
					{:else}
						<div class="line-clamp-2 text-sm font-medium text-surface-900-100">{audit.name}</div>
					{/if}
					{#if audit.framework}
						<div class="mt-0.5 truncate text-[10px] text-surface-500" title={audit.framework}>
							{audit.framework}
						</div>
					{/if}
				</div>
				<div class="shrink-0 text-right">
					<div class="text-3xl font-semibold leading-none tabular-nums text-surface-900-100">
						{audit.progress}<span class="text-base font-medium text-surface-500">%</span>
					</div>
					<div class="mt-1 text-[10px] text-surface-500">{m.progress()}</div>
				</div>
			</div>

			{#if all > 0}
				<!-- one segment per result, in the application's own result colours,
				     each named with its count underneath -->
				<div class="mt-2.5 flex h-2.5 gap-0.5 overflow-hidden rounded-sm">
					{#each parts as part (part.result)}
						<div
							class="h-full min-w-1"
							style="flex: {part.count} 1 0%; background-color: {complianceResultColorMap[
								part.result
							] ?? '#94a3b8'}"
							title="{safeTranslate(part.result)}: {part.count}"
						></div>
					{/each}
				</div>
				<div class="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-[10px] text-surface-600-400">
					{#each parts as part (part.result)}
						<span class="flex items-center gap-1">
							<span
								class="inline-block h-2 w-2 rounded-sm"
								style="background-color: {complianceResultColorMap[part.result] ?? '#94a3b8'}"
							></span>
							{safeTranslate(part.result)}
							<span class="tabular-nums text-surface-800-200">{part.count}</span>
						</span>
					{/each}
				</div>
			{/if}

			{#if audit.score !== null}
				<div class="mt-1.5 text-[11px] text-surface-600-400">
					{m.score()}
					<span class="font-medium tabular-nums text-surface-800-200">
						{score(audit.score)}{audit.max_score !== null ? ` / ${audit.max_score}` : ''}
					</span>
				</div>
			{/if}
		</div>
	{/each}
</div>
