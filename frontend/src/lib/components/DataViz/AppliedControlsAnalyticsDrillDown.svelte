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
		translateFirst
	} from './appliedControlsAnalytics';

	interface Props {
		// Server-loaded analytics for the current URL query.
		analyticsData: any;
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

	function bucketLabel(
		buckets: { key?: string; [k: string]: any }[] | undefined,
		field: string,
		value: string
	) {
		const key = value === UNSET_FILTER_VALUE ? UNSET_KEY : value;
		const bucket = buckets?.find((b) => String(b.key) === key);
		if (!bucket) return value === UNSET_FILTER_VALUE ? m.notSet() : value;
		return translateFirst(String(bucket.key), bucket[field]);
	}

	// Chips for the filters the dashboard itself can set, each removable on its own.
	let drillChips = $derived.by(() => {
		const params = page.url.searchParams;
		const a = analyticsData;
		const chips: { label: string; clear: Record<string, null> }[] = [];
		const choice = (param: string, title: string, buckets: any[] | undefined, field: string) => {
			const values = params.getAll(param);
			if (values.length)
				chips.push({
					label: `${title}: ${values.map((v) => bucketLabel(buckets, field, v)).join(', ')}`,
					clear: { [param]: null }
				});
		};
		choice('status', m.status(), a?.by_status, 'status');
		choice('priority', m.priority(), a?.by_priority, 'priority');
		choice('category', m.category(), a?.by_category, 'category');
		choice('csf_function', m.csfFunction(), a?.by_csf_function, 'csf_function');
		choice('owner', m.owner(), a?.top_owners, 'label');
		choice('folder', m.domain(), a?.top_folders, 'label');
		const etaBucket = a?.eta_buckets?.find(
			(b: { filter?: Record<string, string> }) =>
				b.filter && ETA_PARAMS.every((p) => params.get(p) === (b.filter?.[p] ?? null))
		);
		if (etaBucket) {
			chips.push({
				label: `${m.eta()}: ${ETA_LABELS[etaBucket.key]?.() ?? etaBucket.key}`,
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
