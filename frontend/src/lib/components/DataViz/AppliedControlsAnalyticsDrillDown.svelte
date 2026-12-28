<script lang="ts">
	import AppliedControlsAnalytics from './AppliedControlsAnalytics.svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { m } from '#paraglide/messages.js';
	import { syncTableFilters } from '#lib/utils/tableFilterSearch.js';
	import {
		ETA_LABELS,
		ETA_PARAMS,
		UNSET_FILTER_VALUE,
		UNSET_KEY,
		etaRangeLabel,
		translateFirst,
		type AnalyticsData
	} from './appliedControlsAnalytics';

	interface Props {
		// Server-loaded analytics for the current URL query.
		analyticsData: AnalyticsData | null;
		showBudget?: boolean;
		// Page and endpoint of the table that should get the same filters.
		tableFilterPath?: string;
		tableFilterEndpoint?: string;
	}

	let { analyticsData, showBudget = true, tableFilterPath, tableFilterEndpoint }: Props = $props();

	let ownerBreakdown: 'status' | 'priority' = $state('status');

	$effect(() => {
		if (tableFilterPath)
			syncTableFilters(tableFilterPath, page.url.searchParams, tableFilterEndpoint);
	});

	function drill(changes: Record<string, string | null>) {
		const params = new URLSearchParams(page.url.search);
		for (const [param, value] of Object.entries(changes)) {
			params.delete(param);
			if (value !== null) params.set(param, value);
		}
		goto(`?${params}`, { reset: false });
	}

	// Chips for every active filter on a dimension the dashboard can drill, each removable.
	let drillChips = $derived.by(() => {
		const params = page.url.searchParams;
		const a = analyticsData;
		const chips: { label: string; clear: Record<string, null> }[] = [];
		const choice = <T extends { key?: string }>(
			param: string,
			title: string,
			buckets: T[] | undefined,
			label: (bucket: T) => string
		) => {
			const values = params.getAll(param);
			if (!values.length) return;
			const valueLabel = (value: string) => {
				const key = value === UNSET_FILTER_VALUE ? UNSET_KEY : value;
				const bucket = buckets?.find((b) => String(b.key) === key);
				if (bucket) return label(bucket);
				return value === UNSET_FILTER_VALUE ? m.notSet() : translateFirst(value);
			};
			chips.push({
				label: `${title}: ${values.map(valueLabel).join(', ')}`,
				clear: { [param]: null }
			});
		};
		choice('status', m.status(), a?.by_status, (b) => translateFirst(b.key, b.status));
		choice('priority', m.priority(), a?.by_priority, (b) => translateFirst(b.key, b.priority));
		choice('category', m.category(), a?.by_category, (b) => translateFirst(b.key, b.category));
		choice('csf_function', m.csfFunction(), a?.by_csf_function, (b) =>
			translateFirst(b.key, b.csf_function)
		);
		choice('owner', m.owner(), a?.top_owners, (b) => b.label);
		choice('folder', m.domain(), a?.top_folders, (b) => b.label);
		// A range equal to a bucket's bounds reads as that bucket; any other range as its dates.
		const etaBucket = a?.eta_buckets.find(
			(b) => b.filter && ETA_PARAMS.every((p) => params.get(p) === (b.filter?.[p] ?? null))
		);
		const etaLabel = etaBucket ? ETA_LABELS[etaBucket.key]?.() : etaRangeLabel(params);
		if (etaLabel) {
			chips.push({
				label: `${m.eta()}: ${etaLabel}`,
				clear: Object.fromEntries(ETA_PARAMS.map((p) => [p, null]))
			});
		}
		return chips;
	});
</script>

<div class="flex flex-wrap items-center gap-2 text-xs">
	{#each drillChips as chip (chip.label)}
		<button
			type="button"
			class="chip preset-tonal-primary"
			onclick={() => drill(chip.clear)}
			data-testid="analytics-drill-chip"
		>
			{chip.label}
			<i class="fa-solid fa-xmark ml-1" aria-hidden="true"></i>
		</button>
	{/each}
	<span class="text-surface-600-400 italic">{m.analyticsDrillHint()}</span>
</div>

{#key analyticsData}
	<AppliedControlsAnalytics {analyticsData} {showBudget} onDrill={drill} bind:ownerBreakdown />
{/key}
