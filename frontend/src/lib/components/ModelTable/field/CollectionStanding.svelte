<script lang="ts">
	// Where a metric stands for the period being collected: recorded,
	// recorded late, still due, or late. Opens its definition's Tracking tab,
	// where the other domains measuring the same thing stand.
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import { m } from '#paraglide/messages.js';
	import { getLocale } from '#paraglide/runtime.js';
	import { periodLabel } from '#lib/utils/metrics.js';

	interface Props {
		cell: { state: string; period: string; frequency: string; due: string } | null;
		meta?: any;
	}
	let { cell, meta }: Props = $props();

	const locale = getLocale();
	const period = $derived(cell ? periodLabel(new Date(cell.period), cell.frequency, locale) : '');
	const due = $derived(
		cell?.due
			? new Date(cell.due).toLocaleDateString(locale, {
					day: 'numeric',
					month: 'short',
					timeZone: 'UTC'
				})
			: ''
	);
	const definition = $derived(meta?.metric_definition);
	const LOOKS: Record<string, { classes: string; icon: string }> = {
		late: {
			classes: 'bg-amber-100 dark:bg-amber-900/60 text-amber-800 dark:text-amber-200',
			icon: 'fa-solid fa-triangle-exclamation'
		},
		recorded_late: {
			classes: 'bg-surface-100-900 text-amber-700 dark:text-amber-400',
			icon: 'fa-regular fa-clock'
		},
		recorded: {
			classes: 'bg-success-100 dark:bg-success-900/60 text-success-800 dark:text-success-200',
			icon: 'fa-solid fa-check'
		},
		due: { classes: 'bg-surface-100-900 text-surface-700-300', icon: '' }
	};
	const look = $derived(LOOKS[cell?.state ?? ''] ?? LOOKS.due);
	const text = $derived.by(() => {
		if (cell?.state === 'late') return m.collectionStandingLate({ period });
		if (cell?.state === 'recorded_late') return m.collectionStandingRecordedLate({ period });
		if (cell?.state === 'recorded') return m.collectionStandingRecorded({ period });
		return m.collectionStandingDue({ period, date: due });
	});
	const hint = $derived(
		cell?.state === 'late' || cell?.state === 'recorded_late'
			? m.collectionDueOn({ date: due })
			: undefined
	);
</script>

{#snippet badge()}
	<span
		class="inline-flex items-center gap-1.5 text-xs font-semibold px-2 py-0.5 rounded-full whitespace-nowrap {look.classes}"
		title={hint}
		data-testid="collection-standing"
		data-state={cell?.state}
	>
		{#if look.icon}<i class={look.icon} aria-hidden="true"></i>{/if}{text}
	</span>
{/snippet}

{#if !cell}
	<span class="text-surface-400">—</span>
{:else if definition?.id}
	<Anchor
		breadcrumbAction="push"
		href="/metric-definitions/{definition.id}?tab=tracking"
		label={definition.str ?? definition.name}
		aria-label="{text}. {m.trackAcrossDomains()}"
		class="inline-flex rounded-full hover:underline"
		stopPropagation>{@render badge()}</Anchor
	>
{:else}
	{@render badge()}
{/if}
