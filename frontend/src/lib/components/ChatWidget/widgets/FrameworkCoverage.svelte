<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import type { FrameworkCoverageWidget } from '../types';

	let { widget }: { widget: FrameworkCoverageWidget } = $props();

	const percent = (mapped: number, total: number) =>
		total > 0 ? Math.round((mapped / total) * 100) : 0;
	// a ref_id is the short name of a framework, unless it is a slug longer than the name
	const short = (framework: FrameworkCoverageWidget['frameworks'][number]) =>
		framework.ref_id && framework.ref_id.length <= 30 ? framework.ref_id : framework.name;
</script>

<div
	class="mt-2 w-[26rem] max-w-full overflow-hidden rounded-xl border border-surface-200-800 bg-surface-50-950 shadow-sm"
	data-testid="chat-widget-framework-coverage"
>
	<div class="flex items-center gap-2 px-3 py-2 text-xs font-medium text-surface-600-400">
		<i class="fa-solid fa-diagram-project text-violet-500"></i>
		<span class="truncate">{m.chatWidgetMappingCoverage()}</span>
	</div>
	<!-- both directions: which framework "covers" the other is the reader's question, not ours -->
	{#each widget.frameworks as framework, index}
		{@const other = widget.frameworks[1 - index]}
		{@const share = percent(framework.mapped, framework.total)}
		<div class="border-t border-surface-200-800 px-3 py-2.5">
			<div class="flex items-end justify-between gap-3">
				<div class="min-w-0">
					<div class="line-clamp-2 text-sm font-medium text-surface-900-100" title={framework.name}>
						{short(framework)}
					</div>
					{#if short(framework) !== framework.name}
						<div class="truncate text-[10px] text-surface-500" title={framework.name}>
							{framework.name}
						</div>
					{/if}
				</div>
				<div class="shrink-0 text-3xl font-semibold leading-none tabular-nums text-surface-900-100">
					{share}<span class="text-base font-medium text-surface-500">%</span>
				</div>
			</div>
			<div
				class="mt-2 h-2 overflow-hidden rounded-sm bg-surface-200-800"
				role="meter"
				aria-valuemin="0"
				aria-valuemax="100"
				aria-valuenow={share}
				aria-label={short(framework)}
			>
				<div
					class="h-full rounded-r bg-violet-500 dark:bg-violet-400"
					style="width: {share}%"
				></div>
			</div>
			<div class="mt-1.5 text-[11px] text-surface-600-400">
				{m.chatWidgetMappedTo({
					mapped: framework.mapped,
					total: framework.total,
					framework: short(other)
				})}
			</div>
		</div>
	{/each}
</div>
