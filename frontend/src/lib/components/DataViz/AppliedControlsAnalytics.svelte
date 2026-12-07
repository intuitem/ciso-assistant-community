<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import DonutChart from '#lib/components/Chart/DonutChart.svelte';
	import BarChart from '#lib/components/Chart/BarChart.svelte';
	import SimpleCard from './SimpleCard.svelte';
	import {
		ETA_LABELS,
		ETA_PARAMS,
		UNSET_FILTER_VALUE,
		UNSET_KEY,
		translateFirst
	} from './appliedControlsAnalytics';

	interface Bucket {
		key?: string;
		count: number;
		total: number;
		total_display: string;
	}

	interface AnalyticsData {
		count: number;
		count_with_cost: number;
		total_annual_cost: number;
		total_annual_cost_display: string;
		currency: string;
		by_status: (Bucket & { status: string })[];
		by_priority: (Bucket & { priority: string })[];
		by_category: (Bucket & { category: string })[];
		by_csf_function: (Bucket & { csf_function: string })[];
		eta_buckets: {
			key: string;
			count: number;
			total: number;
			total_display: string;
			filter?: Record<string, string>;
		}[];
		top_owners: {
			key: string;
			label: string;
			count: number;
			total: number;
			total_display: string;
			status_breakdown: { key: string; status: string; count: number }[];
			priority_breakdown?: { key: string; priority: string; count: number }[];
		}[];
		top_folders: {
			key: string;
			label: string;
			count: number;
			total: number;
			total_display: string;
		}[];
	}

	interface Props {
		// Provide either pre-loaded analytics data (server-loaded) ...
		analyticsData?: AnalyticsData | null;
		// ... or a URL to fetch from client-side (e.g. inline on action-plan pages).
		analyticsEndpoint?: string;
		showBudget?: boolean;
		// Called with query params to set (null clears) when a chart item is clicked.
		onDrill?: (params: Record<string, string | null>) => void;
		ownerBreakdown?: 'status' | 'priority';
	}

	let {
		analyticsData = null,
		analyticsEndpoint,
		showBudget = true,
		onDrill,
		ownerBreakdown = $bindable('status')
	}: Props = $props();

	// Owners the caller may not see are merged server-side into one anonymous bucket.
	const RESTRICTED_KEY = '_restricted';

	let fetched: AnalyticsData | null = $state(null);
	let loading = $state(!!analyticsEndpoint && !analyticsData);
	let error = $state(false);
	let currentController: AbortController | null = null;

	async function fetchAnalytics() {
		if (!analyticsEndpoint) return;
		currentController?.abort();
		const controller = new AbortController();
		currentController = controller;
		loading = true;
		error = false;
		try {
			const res = await fetch(analyticsEndpoint, { signal: controller.signal });
			if (!res.ok) {
				if (currentController === controller) error = true;
				return;
			}
			const json = await res.json();
			if (currentController === controller) fetched = json;
		} catch (e) {
			if ((e as DOMException)?.name !== 'AbortError' && currentController === controller) {
				error = true;
			}
		} finally {
			if (currentController === controller) loading = false;
		}
	}

	$effect(() => {
		// Re-fetch when the endpoint changes (filter changes)
		void analyticsEndpoint;
		if (analyticsEndpoint) {
			fetchAnalytics();
		}
	});

	let data = $derived(analyticsData ?? fetched);

	// Donut palettes — stable per dimension so colors don't shuffle across reloads
	const statusColors = [
		'#94a3b8',
		'#3b82f6',
		'#f59e0b',
		'#22c55e',
		'#f97316',
		'#6b7280',
		'#a3a3a3'
	];
	const priorityColorMap: Record<string, string> = {
		'1': '#dc2626',
		'2': '#ea580c',
		'3': '#eab308',
		'4': '#22c55e',
		_unset: '#94a3b8'
	};
	const categoryColors = [
		'#6366f1',
		'#0ea5e9',
		'#14b8a6',
		'#84cc16',
		'#facc15',
		'#f97316',
		'#ec4899',
		'#a855f7'
	];
	// Match the palette used by NightingaleChart on the analytics page so CSF colors
	// stay consistent across the app. Keys are matched case-insensitively against the
	// raw enum (e.g. "govern") or its display label (e.g. "Govern").
	const csfColorMap: Record<string, string> = {
		govern: '#FAE482',
		identify: '#85C4EA',
		protect: '#B29BBA',
		detect: '#FAB647',
		respond: '#E47677',
		recover: '#8ACB93',
		_unset: '#505372'
	};
	const csfFallbackColor = '#505372';

	const etaColors: Record<string, string> = {
		overdue: '#dc2626',
		due_30d: '#f97316',
		due_90d: '#eab308',
		later: '#22c55e',
		no_eta: '#94a3b8'
	};

	function toDonutValues<T extends { key?: string; count: number }>(
		buckets: T[],
		labelField: keyof T
	) {
		// Raw enum key first (e.g. "in_progress"), then the display label (e.g. "In progress").
		return buckets.map((b) => ({
			name: translateFirst(b.key, String(b[labelField] ?? '')),
			value: b.count,
			key: b.key ?? ''
		}));
	}

	// Nullable choice filters select unset values with "--"; status has no such option.
	function drillChoice(param: string, key: string | undefined, nullable = true) {
		if (!onDrill || !key) return;
		if (key === UNSET_KEY && !nullable) return;
		onDrill({ [param]: key === UNSET_KEY ? UNSET_FILTER_VALUE : key });
	}

	function drillOwner(ownerKey: string, extra: Record<string, string | null> = {}) {
		if (!onDrill || ownerKey === RESTRICTED_KEY) return;
		onDrill({ owner: ownerKey, ...extra });
	}

	function drillEta(index: number) {
		const bucket = etaBars.buckets[index];
		if (!onDrill || !bucket?.filter) return;
		onDrill({ ...Object.fromEntries(ETA_PARAMS.map((p) => [p, null])), ...bucket.filter });
	}

	let statusValues = $derived(data ? toDonutValues(data.by_status, 'status') : []);
	let priorityValues = $derived(data ? toDonutValues(data.by_priority, 'priority') : []);
	let priorityColors = $derived(
		data ? data.by_priority.map((b) => priorityColorMap[b.key ?? ''] ?? '#94a3b8') : []
	);
	let hasOwnerPriority = $derived(!!data?.top_owners.some((o) => o.priority_breakdown));
	let categoryValues = $derived(data ? toDonutValues(data.by_category, 'category') : []);
	let csfValues = $derived(data ? toDonutValues(data.by_csf_function, 'csf_function') : []);

	// Colors aligned to csfValues order so each segment gets its CSF-specific color
	// regardless of which functions are present and in what order.
	let csfColorsOrdered = $derived.by(() => {
		if (!data) return [] as string[];
		return data.by_csf_function.map((b) => {
			const candidates = [b.key, b.csf_function].filter(Boolean) as string[];
			for (const c of candidates) {
				const hit = csfColorMap[c.toLowerCase()];
				if (hit) return hit;
			}
			return csfFallbackColor;
		});
	});

	// Map status key → color, reusing the same palette as the by_status donut so the
	// inline owner breakdown bar uses consistent colors across the page.
	let statusColorByKey = $derived.by(() => {
		const map: Record<string, string> = {};
		if (!data) return map;
		data.by_status.forEach((b, i) => {
			if (b.key) map[b.key] = statusColors[i % statusColors.length];
		});
		return map;
	});

	let etaBars = $derived.by(() => {
		const buckets: AnalyticsData['eta_buckets'] = [];
		if (!data?.eta_buckets) return { labels: [] as string[], values: [] as number[], buckets };
		const ordered = ['overdue', 'due_30d', 'due_90d', 'later', 'no_eta'];
		const map = new Map(data.eta_buckets.map((b) => [b.key, b]));
		const labels: string[] = [];
		const values: number[] = [];
		for (const k of ordered) {
			const b = map.get(k);
			if (!b) continue;
			labels.push(ETA_LABELS[k]?.() ?? k);
			values.push(b.count);
			buckets.push(b);
		}
		return { labels, values, buckets };
	});

	function ownerSegments(row: AnalyticsData['top_owners'][number]) {
		if (ownerBreakdown === 'priority') {
			return (row.priority_breakdown ?? []).map((seg) => ({
				key: seg.key,
				param: 'priority',
				value: seg.key === UNSET_KEY ? UNSET_FILTER_VALUE : seg.key,
				count: seg.count,
				color: priorityColorMap[seg.key] ?? '#94a3b8',
				label: translateFirst(seg.priority)
			}));
		}
		return row.status_breakdown.map((seg) => ({
			key: seg.key,
			param: 'status',
			value: seg.key === UNSET_KEY ? null : seg.key,
			count: seg.count,
			color: statusColorByKey[seg.key] ?? '#94a3b8',
			label: translateFirst(seg.key, seg.status)
		}));
	}

	let hasAnyData = $derived(!!data && data.count > 0);
</script>

{#if loading}
	<div class="bg-surface-50-950 p-6 shadow-sm rounded-lg">
		<div class="animate-pulse space-y-4">
			<div class="h-5 bg-surface-200-800 rounded w-1/4"></div>
			<div class="grid grid-cols-1 sm:grid-cols-3 gap-3">
				<div class="h-20 bg-surface-100-900 rounded-lg"></div>
				<div class="h-20 bg-surface-100-900 rounded-lg"></div>
				<div class="h-20 bg-surface-100-900 rounded-lg"></div>
			</div>
			<div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
				<div class="h-64 bg-surface-100-900 rounded-lg"></div>
				<div class="h-64 bg-surface-100-900 rounded-lg"></div>
			</div>
		</div>
	</div>
{:else if error}
	<div class="bg-surface-50-950 p-6 shadow-sm rounded-lg">
		<p class="text-sm text-rose-600">{m.errorLoadingData()}</p>
	</div>
{:else if !hasAnyData}
	<div class="bg-surface-50-950 p-6 shadow-sm rounded-lg">
		<p class="text-sm text-surface-600-400 italic">{m.noAnalyticsData()}</p>
	</div>
{:else if data}
	<div class="space-y-4">
		<!-- KPI row -->
		<div class="grid grid-cols-1 sm:grid-cols-2 2xl:grid-cols-4 gap-3">
			<SimpleCard count={String(data.count)} label={m.totalControls()} emphasis={true} />
			{#if showBudget && data.count_with_cost > 0}
				<SimpleCard count={data.total_annual_cost_display} label={m.totalAnnualCost()} raw={true} />
				<SimpleCard
					count={`${data.count_with_cost} / ${data.count}`}
					label={m.controlsWithCostData()}
					raw={true}
				/>
			{/if}
		</div>

		<!-- ETA distribution -->
		{#if etaBars.labels.length > 0}
			<div class="bg-surface-50-950 rounded-lg shadow-sm p-4">
				<h3 class="text-lg font-semibold text-surface-900-100 mb-2">{m.etaDistribution()}</h3>
				<div class="h-64">
					<BarChart
						name="appliedControlsAnalyticsEta"
						labels={etaBars.labels}
						values={etaBars.values}
						horizontal={true}
						onItemClick={onDrill ? (_, index) => drillEta(index) : undefined}
					/>
				</div>
			</div>
		{/if}

		<!-- Dimension donuts -->
		<div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
			{#if statusValues.length > 0}
				<div class="bg-surface-50-950 rounded-lg shadow-sm p-4">
					<h3 class="text-lg font-semibold text-surface-900-100 mb-2">{m.controlsByStatus()}</h3>
					<div class="h-72">
						<DonutChart
							name="appliedControlsAnalyticsStatus"
							values={statusValues}
							colors={statusColors}
							showPercentage={true}
							onItemClick={onDrill ? (item) => drillChoice('status', item?.key, false) : undefined}
						/>
					</div>
				</div>
			{/if}
			{#if priorityValues.length > 0}
				<div class="bg-surface-50-950 rounded-lg shadow-sm p-4">
					<h3 class="text-lg font-semibold text-surface-900-100 mb-2">{m.controlsByPriority()}</h3>
					<div class="h-72">
						<DonutChart
							name="appliedControlsAnalyticsPriority"
							values={priorityValues}
							colors={priorityColors}
							showPercentage={true}
							onItemClick={onDrill ? (item) => drillChoice('priority', item?.key) : undefined}
						/>
					</div>
				</div>
			{/if}
			{#if categoryValues.length > 0}
				<div class="bg-surface-50-950 rounded-lg shadow-sm p-4">
					<h3 class="text-lg font-semibold text-surface-900-100 mb-2">{m.controlsByCategory()}</h3>
					<div class="h-72">
						<DonutChart
							name="appliedControlsAnalyticsCategory"
							values={categoryValues}
							colors={categoryColors}
							showPercentage={true}
							onItemClick={onDrill ? (item) => drillChoice('category', item?.key) : undefined}
						/>
					</div>
				</div>
			{/if}
			{#if csfValues.length > 0}
				<div class="bg-surface-50-950 rounded-lg shadow-sm p-4">
					<h3 class="text-lg font-semibold text-surface-900-100 mb-2">
						{m.controlsByCsfFunction()}
					</h3>
					<div class="h-72">
						<DonutChart
							name="appliedControlsAnalyticsCsf"
							values={csfValues}
							colors={csfColorsOrdered}
							showPercentage={true}
							onItemClick={onDrill ? (item) => drillChoice('csf_function', item?.key) : undefined}
						/>
					</div>
				</div>
			{/if}
		</div>

		<!-- Top owners + top folders -->
		<div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
			{#if data.top_owners.length > 0}
				<div class="bg-surface-50-950 rounded-lg shadow-sm p-4">
					<div class="flex items-center justify-between gap-2 mb-2">
						<h3 class="text-lg font-semibold text-surface-900-100">{m.topOwners()}</h3>
						{#if hasOwnerPriority}
							<div class="flex rounded-md border border-surface-200-800 text-xs overflow-hidden">
								{#each [{ value: 'status', label: m.status() }, { value: 'priority', label: m.priority() }] as opt (opt.value)}
									<button
										type="button"
										class="px-2 py-1 {ownerBreakdown === opt.value
											? 'preset-filled-primary-500'
											: 'hover:bg-surface-100-900'}"
										aria-pressed={ownerBreakdown === opt.value}
										onclick={() => (ownerBreakdown = opt.value as 'status' | 'priority')}
										data-testid="owner-breakdown-{opt.value}">{opt.label}</button
									>
								{/each}
							</div>
						{/if}
					</div>
					<div class="flex flex-wrap gap-x-3 gap-y-1 text-xs text-surface-600-400 mb-3">
						{#if ownerBreakdown === 'priority'}
							{#each data.by_priority as p (p.key ?? p.priority)}
								<div class="flex items-center gap-1.5">
									<span
										class="inline-block h-2.5 w-2.5 rounded-sm"
										style="background-color: {priorityColorMap[p.key ?? ''] ?? '#94a3b8'};"
									></span>
									<span>{translateFirst(p.priority)}</span>
								</div>
							{/each}
						{:else}
							{#each data.by_status as s (s.key ?? s.status)}
								<div class="flex items-center gap-1.5">
									<span
										class="inline-block h-2.5 w-2.5 rounded-sm"
										style="background-color: {statusColorByKey[s.key ?? ''] ?? '#94a3b8'};"
									></span>
									<span>{translateFirst(s.key, s.status)}</span>
								</div>
							{/each}
						{/if}
					</div>
					<table class="w-full text-sm">
						<thead>
							<tr class="text-left text-xs text-surface-600-400 border-b">
								<th class="py-1">{m.owner()}</th>
								<th class="py-1">
									{ownerBreakdown === 'priority' ? m.controlsByPriority() : m.controlsByStatus()}
								</th>
								<th class="py-1 text-right">{m.count()}</th>
								{#if showBudget && data.count_with_cost > 0}
									<th class="py-1 text-right">{m.cost()}</th>
								{/if}
							</tr>
						</thead>
						<tbody>
							{#each data.top_owners as row (row.key)}
								{@const ownerDrillable = !!onDrill && row.key !== RESTRICTED_KEY}
								<tr class="border-b last:border-b-0">
									<td class="py-1.5">
										{#if ownerDrillable}
											<button
												type="button"
												class="text-left hover:underline"
												onclick={() => drillOwner(row.key)}>{row.label}</button
											>
										{:else}
											{row.label}
										{/if}
									</td>
									<td class="py-1.5 w-1/3">
										<div class="flex h-2 w-full rounded bg-surface-100-900">
											{#each ownerSegments(row) as seg (seg.key)}
												{@const pct = (seg.count / row.count) * 100}
												{@const segDrillable = ownerDrillable && seg.value !== null}
												<svelte:element
													this={segDrillable ? 'button' : 'div'}
													type={segDrillable ? 'button' : undefined}
													aria-label={segDrillable
														? `${row.label}, ${seg.label}: ${seg.count}`
														: undefined}
													class="relative block h-full group first:rounded-l last:rounded-r {segDrillable
														? 'cursor-pointer focus-visible:outline-2 focus-visible:outline-primary-500'
														: ''}"
													style="width: {pct}%; background-color: {seg.color};"
													onclick={segDrillable
														? () => drillOwner(row.key, { [seg.param]: seg.value })
														: undefined}
												>
													<span
														class="absolute bottom-full left-1/2 -translate-x-1/2 mb-1 px-2 py-1 text-xs whitespace-nowrap bg-gray-900 text-white rounded opacity-0 pointer-events-none group-hover:opacity-100 group-focus-visible:opacity-100 transition-opacity z-10 shadow"
													>
														{seg.label}: {seg.count}
													</span>
												</svelte:element>
											{/each}
										</div>
									</td>
									<td class="py-1.5 text-right tabular-nums">{row.count}</td>
									{#if showBudget && data.count_with_cost > 0}
										<td class="py-1.5 text-right tabular-nums text-surface-600-400">
											{row.total_display}
										</td>
									{/if}
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			{/if}
			{#if data.top_folders.length > 0}
				<div class="bg-surface-50-950 rounded-lg shadow-sm p-4">
					<h3 class="text-lg font-semibold text-surface-900-100 mb-2">{m.topDomains()}</h3>
					<table class="w-full text-sm">
						<thead>
							<tr class="text-left text-xs text-surface-600-400 border-b">
								<th class="py-1">{m.folder()}</th>
								<th class="py-1 text-right">{m.count()}</th>
								{#if showBudget && data.count_with_cost > 0}
									<th class="py-1 text-right">{m.cost()}</th>
								{/if}
							</tr>
						</thead>
						<tbody>
							{#each data.top_folders as row (row.key)}
								<tr class="border-b last:border-b-0">
									<td class="py-1.5">
										{#if onDrill}
											<button
												type="button"
												class="text-left hover:underline"
												onclick={() => onDrill({ folder: row.key })}>{row.label}</button
											>
										{:else}
											{row.label}
										{/if}
									</td>
									<td class="py-1.5 text-right tabular-nums">{row.count}</td>
									{#if showBudget && data.count_with_cost > 0}
										<td class="py-1.5 text-right tabular-nums text-surface-600-400">
											{row.total_display}
										</td>
									{/if}
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			{/if}
		</div>
	</div>
{/if}
