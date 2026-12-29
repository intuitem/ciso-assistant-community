<script lang="ts">
	// Where a definition's metrics stand for the period being collected,
	// and the way into its Tracking tab.
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import { m } from '#paraglide/messages.js';

	interface Props {
		cell: {
			metrics: number;
			owed: number;
			recorded: number;
			recorded_late: number;
			late: number;
			due: number;
		} | null;
		meta?: any;
	}
	let { cell, meta }: Props = $props();
	const counted = $derived(
		!cell
			? ''
			: cell.owed > 0
				? m.collectionSummaryOnTime({ count: cell.recorded, total: cell.owed })
				: m.collectionSummaryMetrics({ count: cell.metrics })
	);
	const late = $derived(cell && cell.late > 0 ? m.collectionLatePill({ count: cell.late }) : '');
</script>

{#if !cell || cell.metrics === 0}
	<span class="text-surface-400">—</span>
{:else}
	<Anchor
		breadcrumbAction="push"
		href="/metric-definitions/{meta?.id}?tab=tracking"
		label={meta?.name}
		aria-label={[counted, late, m.trackAcrossDomains()].filter(Boolean).join('. ')}
		class="inline-flex items-center gap-2 whitespace-nowrap"
		stopPropagation
		data-testid="collection-summary"
	>
		{#if cell.owed > 0}
			<span
				class="font-semibold tabular-nums {cell.recorded === cell.owed
					? 'text-success-700 dark:text-success-400'
					: ''}">{counted}</span
			>
		{:else}
			<span class="text-surface-500">{counted}</span>
		{/if}
		{#if late}
			<span
				class="text-xs font-semibold px-2 py-0.5 rounded-full bg-amber-100 dark:bg-amber-900/60 text-amber-800 dark:text-amber-200"
				>{late}</span
			>
		{/if}
	</Anchor>
{/if}
