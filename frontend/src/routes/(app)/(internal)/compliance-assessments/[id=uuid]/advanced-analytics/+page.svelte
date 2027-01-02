<script lang="ts">
	import { roundScore } from '#lib/utils/helpers.js';
	import { mountThemeAwareChart } from '#lib/utils/echartsTheme.js';
	import DonutChart from '#lib/components/Chart/DonutChart.svelte';
	import StackedBarsNormalized from '#lib/components/Chart/StackedBarsNormalized.svelte';
	import BarChart from '#lib/components/Chart/BarChart.svelte';
	import RadarChart from '#lib/components/Chart/RadarChart.svelte';
	import LoadingSpinner from '#lib/components/utils/LoadingSpinner.svelte';
	import { complianceResultColorMap } from '#lib/utils/constants.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { m } from '#paraglide/messages.js';
	import ScorePair from '#lib/components/ComplianceAssessment/ScorePair.svelte';
	import type { PageData } from './$types';

	interface Props {
		data: PageData;
	}

	let { data }: Props = $props();

	let combinedOpen = $state(true);

	// Flatten the combined_tree into EVERY assessable requirement (all
	// implementation groups), in tree order, with own vs effective values and the
	// inheritance source when one applies. Drives both the donut and the table so
	// they always reflect the same full set.
	function flattenAssessable(tree: Record<string, any>): any[] {
		const out: any[] = [];
		const walk = (nodes: Record<string, any>) => {
			for (const node of Object.values(nodes ?? {})) {
				if (node?.assessable) {
					const inh = node.inheritance?.inherited ? node.inheritance : null;
					out.push({
						ref_id: node.ref_id,
						name: node.name,
						own_result: node.result ?? 'not_assessed',
						own_score: node.score,
						effective_result: inh ? inh.effective_result : (node.result ?? 'not_assessed'),
						effective_score: inh ? inh.effective_score : node.score,
						scale_max: inh ? inh.scale?.max : node.max_score,
						inherited: !!inh,
						inheritance: inh
					});
				}
				if (node?.children) walk(node.children);
			}
		};
		walk(tree);
		return out;
	}

	function distFromRows(rows: any[]): Record<string, number> {
		const dist: Record<string, number> = {
			not_assessed: 0,
			partially_compliant: 0,
			non_compliant: 0,
			compliant: 0,
			not_applicable: 0
		};
		for (const r of rows) if (r.effective_result in dist) dist[r.effective_result]++;
		return dist;
	}

	function strategyLabel(strategy: string): string {
		switch (strategy) {
			case 'parent_wins':
				return m.auditTreeAggregationParentWins();
			case 'child_wins':
				return m.auditTreeAggregationChildWins();
			case 'best_case':
				return m.auditTreeAggregationBestCase();
			case 'worst_case':
				return m.auditTreeAggregationWorstCase();
			default:
				return m.auditTreeAggregationNone();
		}
	}

	function inhPathTitle(inh: any): string {
		return (inh?.path ?? [])
			.map(
				(e: any) =>
					`${e.folder_name ?? '—'} · ${e.ca_name}: ${e.result ? safeTranslate(e.result) : '—'}`
			)
			.join('  ←  ');
	}

	const RESULT_KEYS = [
		'not_assessed',
		'partially_compliant',
		'non_compliant',
		'compliant',
		'not_applicable'
	];
	const RESULT_COLORS = RESULT_KEYS.map((k) => complianceResultColorMap[k]);

	const controlStatusColors: Record<string, string> = {
		'--': '#9ca3af',
		to_do: '#9ca3af',
		in_progress: '#f59e0b',
		on_hold: '#6366f1',
		active: '#22c55e',
		deprecated: '#ef4444'
	};

	const evidenceStatusColors: Record<string, string> = {
		'--': '#9ca3af',
		draft: '#9ca3af',
		missing: '#ef4444',
		in_review: '#f59e0b',
		approved: '#22c55e',
		rejected: '#e11d48'
	};

	function buildSectionChartData(sections: any[]) {
		const chartData = sections.map((s: any) => RESULT_KEYS.map((k) => s.results[k] || 0));
		const names = sections.map((s: any) => (s.ref_id ? s.ref_id + ' ' : '') + s.name);
		return { data: chartData, names };
	}

	// A sum has no fixed scale to compare the target with
	let timelineTarget: number | null = $derived(
		data.compliance_assessment.score_calculation_method === 'sum'
			? null
			: (data.compliance_assessment.target_score ?? null)
	);

	function initTimelineChart(el: HTMLElement, timeline: any[]) {
		let dispose: (() => void) | undefined;
		let active = true;

		import('echarts').then((echarts) => {
			if (!active || !el.isConnected) return;
			dispose = mountThemeAwareChart(echarts, el, () => {
				const dates = timeline.map((t: any) => t.date);
				const hasScores = timeline.some((t: any) => t.score != null && t.score >= 0);
				const areaSeries = RESULT_KEYS.map((key) => ({
					name: safeTranslate(key),
					type: 'line',
					stack: 'total',
					smooth: true,
					showSymbol: false,
					areaStyle: { opacity: 0.5 },
					lineStyle: { width: 1.5 },
					emphasis: { focus: 'series' },
					yAxisIndex: 0,
					data: timeline.map((t: any) => t.per_result[key] || 0),
					itemStyle: { color: complianceResultColorMap[key] }
				}));
				const series: any[] = [...areaSeries];
				if (hasScores) {
					series.push({
						name: safeTranslate('score'),
						type: 'line',
						smooth: true,
						showSymbol: true,
						lineStyle: { width: 2.5 },
						emphasis: { focus: 'series' },
						yAxisIndex: 1,
						data: timeline.map((t: any) => (t.score >= 0 ? roundScore(t.score) : null)),
						itemStyle: { color: '#6366f1' },
						symbol: 'circle',
						symbolSize: 5
					});
					if (timelineTarget !== null) {
						series.push({
							name: m.targetScore(),
							type: 'line',
							// A lone point draws no line: show its symbol
							showSymbol: timeline.length === 1,
							lineStyle: { width: 1.5, type: 'dashed' },
							yAxisIndex: 1,
							data: timeline.map(() => timelineTarget),
							itemStyle: { color: '#f59e0b' }
						});
					}
				}
				return {
					backgroundColor: 'transparent',
					tooltip: {
						trigger: 'axis',
						backgroundColor: '#1e293b',
						borderColor: '#334155',
						textStyle: { color: '#f1f5f9', fontSize: 12 }
					},
					legend: { top: 0, textStyle: { fontSize: 11, color: '#64748b' } },
					grid: { left: 45, right: hasScores ? 50 : 16, top: 36, bottom: 28 },
					xAxis: {
						type: 'category',
						data: dates,
						axisLine: { lineStyle: { color: 'rgba(148, 163, 184, 0.3)' } },
						axisLabel: { color: '#94a3b8', fontSize: 10 }
					},
					yAxis: [
						{
							type: 'value',
							splitLine: { lineStyle: { color: 'rgba(148, 163, 184, 0.2)' } },
							axisLabel: { color: '#94a3b8', fontSize: 10 }
						},
						...(hasScores
							? [
									{
										type: 'value',
										position: 'right',
										splitLine: { show: false },
										axisLabel: { color: '#6366f1', fontSize: 10 },
										axisLine: { show: true, lineStyle: { color: '#6366f1' } },
										name: safeTranslate('score'),
										nameTextStyle: { color: '#6366f1', fontSize: 10 }
									}
								]
							: [])
					],
					series
				};
			});
		});

		return {
			destroy() {
				active = false;
				dispose?.();
			}
		};
	}

	const shown = (value: number | null) => (value == null ? value : roundScore(value));
	const below = (value: number | null, target: number | null | undefined) =>
		value != null && target != null && value < target;
	// Chip colour: amber when under the audit's (or group's) target
	const chip = (base: string, value: number | null, target: number | null | undefined) =>
		below(value, target)
			? 'bg-amber-100 text-amber-800 ring-1 ring-amber-300 dark:bg-amber-950 dark:text-amber-200 dark:ring-amber-800'
			: base;

	let openGroups: Record<string, boolean> = $state({});
</script>

<div class="flex flex-col gap-5 pb-8">
	<!-- Header -->
	<div
		class="relative overflow-hidden rounded-xl bg-gradient-to-br from-slate-800 via-slate-900 to-indigo-950 px-8 py-6"
	>
		<div
			class="absolute inset-0 opacity-[0.07]"
			style="background-image: radial-gradient(circle at 20% 50%, white 1px, transparent 1px), radial-gradient(circle at 80% 20%, white 1px, transparent 1px); background-size: 32px 32px, 48px 48px;"
		></div>
		<div class="relative">
			<a
				href={`/compliance-assessments/${data.compliance_assessment.id}`}
				class="inline-flex items-center gap-1.5 text-xs text-slate-400 hover:text-white transition-colors mb-3"
			>
				<i class="fa-solid fa-arrow-left text-[10px]"></i>
				{data.compliance_assessment.name}
			</a>
			<div class="flex items-center gap-3">
				<div
					class="flex items-center justify-center w-10 h-10 rounded-lg bg-white/10 backdrop-blur-sm"
				>
					<i class="fa-solid fa-chart-line text-indigo-300 text-lg"></i>
				</div>
				<div>
					<h1 class="text-xl font-semibold text-white tracking-tight">
						{m.advancedAnalytics()}
					</h1>
					<p class="text-xs text-slate-400 mt-0.5">
						{data.compliance_assessment.framework?.name ?? ''}
					</p>
				</div>
			</div>
		</div>
	</div>

	<!-- Compliance Over Time -->
	<section class="rounded-xl border border-surface-200-800 bg-surface-50-950 overflow-hidden">
		<div class="border-b border-surface-100-900 px-6 py-4 flex items-center gap-2.5">
			<span
				class="flex items-center justify-center w-7 h-7 rounded-md bg-violet-50 text-violet-500 dark:bg-violet-950 dark:text-violet-300"
			>
				<i class="fa-solid fa-timeline text-xs"></i>
			</span>
			<h2 class="text-sm font-semibold text-surface-800-200 tracking-tight">
				{m.complianceOverTime()}
			</h2>
		</div>
		<div class="p-6">
			{#await data.stream.complianceTimeline}
				<div class="flex items-center justify-center h-64"><LoadingSpinner /></div>
			{:then timelineData}
				{@const timeline = timelineData.timeline}
				{#if timeline && timeline.length > 0}
					<div class="h-72" use:initTimelineChart={timeline}></div>
				{:else}
					<div class="flex flex-col items-center justify-center py-12 text-surface-500">
						<i class="fa-solid fa-chart-area text-3xl mb-2 opacity-30"></i>
						<p class="text-sm">{m.nothingToShowYet()}</p>
					</div>
				{/if}
			{:catch}
				<p class="text-red-500 text-center py-8 text-sm">{m.anErrorOccurred()}</p>
			{/await}
		</div>
	</section>

	<!-- Domain-tree inheritance -->
	{#await data.stream.combinedTree then combined}
		{#if combined && combined.strategy && combined.strategy !== 'none' && combined.ancestors?.length > 0}
			{@const rows = flattenAssessable(combined.tree)}
			{@const dist = distFromRows(rows)}
			{@const total = rows.length}
			{@const inheritedCount = rows.filter((r) => r.inherited).length}
			<section class="rounded-xl border border-surface-200-800 bg-surface-50-950 overflow-hidden">
				<button
					type="button"
					onclick={() => (combinedOpen = !combinedOpen)}
					class="w-full border-b border-surface-100-900 px-6 py-4 flex items-center gap-2.5 cursor-pointer hover:bg-surface-50-950 transition-colors"
					aria-expanded={combinedOpen}
				>
					<span
						class="flex items-center justify-center w-7 h-7 rounded-md bg-emerald-50 text-emerald-500 dark:bg-emerald-950 dark:text-emerald-300"
					>
						<i class="fa-solid fa-code-branch text-xs"></i>
					</span>
					<h2 class="text-sm font-semibold text-surface-800-200 tracking-tight">
						{m.combinedView()}
					</h2>
					<span class="text-xs text-surface-500">{strategyLabel(combined.strategy)}</span>
					<i
						class="fa-solid fa-chevron-down text-xs text-surface-500 ml-auto transition-transform {combinedOpen
							? ''
							: '-rotate-90'}"
					></i>
				</button>
				<div class="p-6 space-y-6 {combinedOpen ? '' : 'hidden'}">
					<!-- Split progress bar: effective results across ALL requirements (every IG) -->
					<div>
						<div class="flex items-center justify-between mb-2">
							<p class="text-xs text-surface-600-400">
								{m.combinedResults()} ({total})
							</p>
							<span class="text-xs text-surface-600-400 inline-flex items-center gap-1.5">
								<span class="inline-block w-2 h-2 rounded-full bg-emerald-200"></span>
								{m.inheritedRequirements()}:
								<strong class="text-surface-700-300">{inheritedCount}</strong>
								/ {total}
							</span>
						</div>
						<div class="flex w-full h-6 rounded-md overflow-hidden bg-surface-100-900">
							{#each RESULT_KEYS as k, i}
								{@const v = dist[k] ?? 0}
								{#if v > 0}
									{@const pct = (v / total) * 100}
									<div
										class="h-full flex items-center justify-center text-[10px] font-medium text-surface-700-300/80"
										style="width:{pct}%; background:{RESULT_COLORS[i]}"
										title="{safeTranslate(k)}: {v} ({Math.round(pct)}%)"
									>
										{#if pct >= 7}{Math.round(pct)}%{/if}
									</div>
								{/if}
							{/each}
						</div>
						<div class="flex flex-wrap gap-x-4 gap-y-1 mt-3 text-xs text-surface-600-400">
							{#each RESULT_KEYS as k, i}
								{@const v = dist[k] ?? 0}
								{#if v > 0}
									<span class="inline-flex items-center gap-1.5">
										<span
											class="inline-block w-2.5 h-2.5 rounded-sm"
											style="background:{RESULT_COLORS[i]}"
										></span>
										{safeTranslate(k)}
										<span class="text-surface-500">{v} ({Math.round((v / total) * 100)}%)</span>
									</span>
								{/if}
							{/each}
						</div>
					</div>

					<!-- Full combined table: every requirement, inherited rows highlighted -->
					<div class="overflow-x-auto">
						<table class="w-full text-sm">
							<thead>
								<tr class="text-left text-surface-600-400 border-b border-surface-100-900">
									<th class="py-2 pr-3">{m.requirement()}</th>
									<th class="py-2 px-3">{m.effectiveResult()}</th>
									<th class="py-2 px-3 text-right">{m.score()}</th>
									<th class="py-2 pl-3">{m.inheritedFrom()}</th>
								</tr>
							</thead>
							<tbody>
								{#each rows as row}
									<tr
										class="border-b border-surface-100-900 {row.inherited
											? 'bg-emerald-50/50 dark:bg-emerald-950/50'
											: ''}"
									>
										<td class="py-2 pr-3">
											<span class="font-mono text-xs text-surface-500">{row.ref_id ?? ''}</span>
											{row.name ?? ''}
										</td>
										<td class="py-2 px-3">
											<span class="inline-flex items-center gap-1.5">
												<span
													class="inline-block w-2 h-2 rounded-full"
													style="background:{complianceResultColorMap[row.effective_result] ??
														'#9ca3af'}"
												></span>
												<span class={row.inherited ? 'font-medium' : ''}
													>{safeTranslate(row.effective_result)}</span
												>
											</span>
										</td>
										<td class="py-2 px-3 text-right font-mono">
											{row.effective_score ?? '—'}
											{#if row.effective_score != null && row.scale_max != null}
												<span class="text-xs text-surface-500 dark:text-surface-400"
													>/ {row.scale_max}</span
												>
											{/if}
										</td>
										<td class="py-2 pl-3">
											{#if row.inherited && row.inheritance?.source}
												<a
													class="anchor inline-flex items-center gap-1"
													href="/compliance-assessments/{row.inheritance.source.ca_id}"
													title={inhPathTitle(row.inheritance)}
												>
													<i class="fa-solid fa-arrow-up-right-from-square text-[10px]"></i>
													<span class="text-surface-500"
														>{row.inheritance.source.folder_name ?? '—'} ·</span
													>
													{row.inheritance.source.ca_name}
												</a>
											{:else}
												<span class="text-surface-400">—</span>
											{/if}
										</td>
									</tr>
								{/each}
							</tbody>
						</table>
					</div>
				</div>
			</section>
		{/if}
	{/await}

	<!-- Compliance by Section -->
	<section class="rounded-xl border border-surface-200-800 bg-surface-50-950 overflow-hidden">
		<div class="border-b border-surface-100-900 px-6 py-4 flex items-center gap-2.5">
			<span
				class="flex items-center justify-center w-7 h-7 rounded-md bg-blue-50 text-blue-500 dark:bg-blue-950 dark:text-blue-300"
			>
				<i class="fa-solid fa-layer-group text-xs"></i>
			</span>
			<h2 class="text-sm font-semibold text-surface-800-200 tracking-tight">
				{m.complianceBySection()}
			</h2>
		</div>
		<div class="p-6">
			{#await data.stream.sectionCompliance}
				<div class="flex items-center justify-center h-64"><LoadingSpinner /></div>
			{:then sectionData}
				{@const sections = sectionData.sections}
				{#if sections && sections.length > 0}
					{@const chartInfo = buildSectionChartData(sections)}
					<div class="h-[400px]">
						<StackedBarsNormalized
							name="section_compliance"
							data={chartInfo.data}
							names={chartInfo.names}
							uuids={[]}
							colors={RESULT_COLORS}
							seriesNames={RESULT_KEYS.map((k) => safeTranslate(k))}
						/>
					</div>
					{@const scoredSections = sections.filter(
						(s: any) => s.implementation_score !== null && s.scored_count > 0
					)}
					{#if data.compliance_assessment.scoring_enabled && scoredSections.length > 0}
						{@const isSum = sectionData.score_calculation_method === 'sum'}
						{@const baseMax = sectionData.max_score ?? 100}
						{@const showDocRadar =
							data.compliance_assessment.show_documentation_score &&
							scoredSections.some((s: any) => s.documentation_score !== null)}
						<div class="mt-5 border-t border-surface-100-900 pt-5">
							<div class="grid {showDocRadar ? 'grid-cols-1 lg:grid-cols-2' : 'grid-cols-1'} gap-5">
								<ScorePair>
									{#snippet implementation()}
										<div class="h-[400px]">
											<RadarChart
												name="section_scores_radar"
												title={m.implementationScore()}
												labels={scoredSections.map((s: any) => ({
													name: (s.ref_id ? s.ref_id + ' ' : '') + s.name,
													max: isSum ? baseMax * (s.total_weight || 1) : baseMax
												}))}
												values={scoredSections.map((s: any) => roundScore(s.implementation_score))}
												height="h-full"
											/>
										</div>
									{/snippet}
									{#snippet documentation()}
										{#if showDocRadar}
											{@const docScoredSections = scoredSections.filter(
												(s: any) => s.documentation_score !== null
											)}
											<div class="h-[400px]">
												<RadarChart
													name="section_doc_scores_radar"
													title={m.documentationScore()}
													labels={docScoredSections.map((s: any) => ({
														name: (s.ref_id ? s.ref_id + ' ' : '') + s.name,
														max: isSum ? baseMax * (s.total_weight || 1) : baseMax
													}))}
													values={docScoredSections.map((s: any) =>
														roundScore(s.documentation_score)
													)}
													height="h-full"
												/>
											</div>
										{/if}
									{/snippet}
								</ScorePair>
							</div>
						</div>
					{/if}
					{#if data.compliance_assessment.scoring_enabled && sections.some((s: any) => s.scored_count > 0)}
						<div class="mt-5 border-t border-surface-100-900 pt-5">
							<table class="w-full text-sm">
								<thead>
									<tr class="text-xs text-surface-500">
										<th class="pb-2 pr-4 text-left font-medium">{m.section()}</th>
										<th class="pb-2 pr-4 text-right font-medium">{m.assessable()}</th>
										{#if data.compliance_assessment.show_documentation_score}
											<th class="pb-2 pr-4 text-right font-medium">{m.maturity()}</th>
										{/if}
										<ScorePair>
											{#snippet implementation()}
												<th class="pb-2 pr-4 text-right font-medium">{m.implementationScore()}</th>
											{/snippet}
											{#snippet documentation()}
												{#if data.compliance_assessment.show_documentation_score}
													<th class="pb-2 pr-4 text-right font-medium">{m.documentationScore()}</th>
												{/if}
											{/snippet}
										</ScorePair>
									</tr>
								</thead>
								<tbody>
									{#each sections as section, i}
										<tr
											class="border-t border-surface-100-900 {i % 2 === 0
												? 'bg-surface-50-950/50'
												: ''}"
										>
											<td class="py-2.5 pr-4 text-surface-700-300"
												>{section.ref_id ? section.ref_id + ' ' : ''}{section.name}</td
											>
											<td class="py-2.5 pr-4 text-right tabular-nums text-surface-600-400"
												>{section.total_assessable}</td
											>
											{#if data.compliance_assessment.show_documentation_score}
												<td class="py-2.5 pr-4 text-right">
													{#if section.maturity_score !== null}
														<span
															class="inline-flex items-center justify-center min-w-[2.5rem] rounded-full bg-violet-50 text-violet-700 dark:bg-violet-950 dark:text-violet-300 text-xs font-medium px-2 py-0.5"
															>{shown(section.maturity_score)}</span
														>
													{:else}
														<span class="text-surface-400">&mdash;</span>
													{/if}
												</td>
											{/if}
											<ScorePair>
												{#snippet implementation()}
													<td class="py-2.5 pr-4 text-right">
														{#if section.implementation_score !== null}
															<span
																class="inline-flex items-center justify-center min-w-[2.5rem] rounded-full bg-indigo-50 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300 text-xs font-medium px-2 py-0.5"
																>{shown(section.implementation_score)}</span
															>
														{:else}
															<span class="text-surface-400">&mdash;</span>
														{/if}
													</td>
												{/snippet}
												{#snippet documentation()}
													{#if data.compliance_assessment.show_documentation_score}
														<td class="py-2.5 pr-4 text-right">
															{#if section.documentation_score !== null}
																<span
																	class="inline-flex items-center justify-center min-w-[2.5rem] rounded-full bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300 text-xs font-medium px-2 py-0.5"
																	>{shown(section.documentation_score)}</span
																>
															{:else}
																<span class="text-surface-400">&mdash;</span>
															{/if}
														</td>
													{/if}
												{/snippet}
											</ScorePair>
										</tr>
									{/each}
								</tbody>
							</table>
						</div>
					{/if}
				{:else}
					<div class="flex flex-col items-center justify-center py-12 text-surface-500">
						<i class="fa-solid fa-layer-group text-3xl mb-2 opacity-30"></i>
						<p class="text-sm">{m.nothingToShowYet()}</p>
					</div>
				{/if}
			{:catch}
				<p class="text-red-500 text-center py-8 text-sm">{m.anErrorOccurred()}</p>
			{/await}
		</div>
	</section>

	<!-- Coverage Row: Controls + Evidence side by side -->
	<div class="grid grid-cols-1 lg:grid-cols-2 gap-5">
		<!-- Controls Coverage -->
		<section class="rounded-xl border border-surface-200-800 bg-surface-50-950 overflow-hidden">
			<div class="border-b border-surface-100-900 px-6 py-4 flex items-center gap-2.5">
				<span
					class="flex items-center justify-center w-7 h-7 rounded-md bg-emerald-50 text-emerald-500 dark:bg-emerald-950 dark:text-emerald-300"
				>
					<i class="fa-solid fa-shield-halved text-xs"></i>
				</span>
				<h2 class="text-sm font-semibold text-surface-800-200 tracking-tight">
					{m.controlsCoverage()}
				</h2>
			</div>
			<div class="p-6">
				{#await data.stream.controlsCoverage}
					<div class="flex items-center justify-center h-48"><LoadingSpinner /></div>
				{:then coverage}
					<!-- Big coverage number -->
					<div class="flex items-center gap-5 mb-5">
						<div
							class="relative flex items-center justify-center w-20 h-20 rounded-2xl bg-gradient-to-br from-emerald-50 to-teal-50 dark:from-emerald-950 dark:to-teal-950"
						>
							<span class="text-2xl font-bold text-emerald-700 dark:text-emerald-300"
								>{coverage.coverage_percent}%</span
							>
						</div>
						<div class="flex-1 space-y-2">
							<div class="flex items-center justify-between text-sm">
								<span class="text-surface-600-400">{m.requirementsWithControls()}</span>
								<span class="font-semibold text-emerald-600 dark:text-emerald-400 tabular-nums"
									>{coverage.with_controls}</span
								>
							</div>
							<div class="flex items-center justify-between text-sm">
								<span class="text-surface-600-400">{m.requirementsWithoutControls()}</span>
								<span class="font-semibold text-red-400 tabular-nums"
									>{coverage.without_controls}</span
								>
							</div>
							<!-- Mini bar -->
							{#if coverage.with_controls + coverage.without_controls > 0}
								<div class="flex h-2 rounded-full overflow-hidden bg-red-100 dark:bg-red-950">
									<div
										class="bg-emerald-400 rounded-full transition-[width]"
										style="width: {(coverage.with_controls /
											(coverage.with_controls + coverage.without_controls)) *
											100}%"
									></div>
								</div>
							{/if}
						</div>
					</div>
					<!-- Status distribution inline -->
					{#if Object.keys(coverage.control_status_distribution).length > 0}
						<div class="border-t border-surface-100-900 pt-4">
							<p class="text-xs text-surface-500 font-medium mb-3">
								{safeTranslate('controlStatusDistribution')}
							</p>
							<div class="flex flex-wrap gap-2">
								{#each Object.entries(coverage.control_status_distribution) as [status, count]}
									<span
										class="inline-flex items-center gap-1.5 rounded-full border border-surface-200-800 bg-surface-50-950 px-3 py-1 text-xs text-surface-600-400"
									>
										<span
											class="w-2 h-2 rounded-full"
											style="background-color: {controlStatusColors[status] || '#9ca3af'}"
										></span>
										{safeTranslate(status)}
										<span class="font-semibold text-surface-800-200">{count}</span>
									</span>
								{/each}
							</div>
						</div>
					{/if}
				{:catch}
					<p class="text-red-500 text-center py-8 text-sm">{m.anErrorOccurred()}</p>
				{/await}
			</div>
		</section>

		<!-- Evidence Coverage -->
		<section class="rounded-xl border border-surface-200-800 bg-surface-50-950 overflow-hidden">
			<div class="border-b border-surface-100-900 px-6 py-4 flex items-center gap-2.5">
				<span
					class="flex items-center justify-center w-7 h-7 rounded-md bg-sky-50 text-sky-500 dark:bg-sky-950 dark:text-sky-300"
				>
					<i class="fa-solid fa-file-circle-check text-xs"></i>
				</span>
				<h2 class="text-sm font-semibold text-surface-800-200 tracking-tight">
					{m.evidenceCoverage()}
				</h2>
			</div>
			<div class="p-6">
				{#await data.stream.evidenceCoverage}
					<div class="flex items-center justify-center h-48"><LoadingSpinner /></div>
				{:then coverage}
					<div class="flex items-center gap-5 mb-5">
						<div
							class="relative flex items-center justify-center w-20 h-20 rounded-2xl bg-gradient-to-br from-sky-50 to-blue-50 dark:from-sky-950 dark:to-blue-950"
						>
							<span class="text-2xl font-bold text-sky-700 dark:text-sky-300"
								>{coverage.coverage_percent}%</span
							>
						</div>
						<div class="flex-1 space-y-2">
							<div class="flex items-center justify-between text-sm">
								<span class="text-surface-600-400">{m.requirementsWithEvidence()}</span>
								<span class="font-semibold text-sky-600 dark:text-sky-400 tabular-nums"
									>{coverage.with_evidence}</span
								>
							</div>
							<div class="flex items-center justify-between text-sm">
								<span class="text-surface-600-400">{m.requirementsWithoutEvidence()}</span>
								<span class="font-semibold text-red-400 tabular-nums"
									>{coverage.without_evidence}</span
								>
							</div>
							{#if coverage.with_evidence + coverage.without_evidence > 0}
								<div class="flex h-2 rounded-full overflow-hidden bg-red-100 dark:bg-red-950">
									<div
										class="bg-sky-400 rounded-full transition-[width]"
										style="width: {(coverage.with_evidence /
											(coverage.with_evidence + coverage.without_evidence)) *
											100}%"
									></div>
								</div>
							{/if}
						</div>
					</div>
					<!-- Evidence type pills -->
					{#if coverage.with_evidence > 0}
						<div class="border-t border-surface-100-900 pt-4">
							<div class="flex flex-wrap gap-2">
								{#if coverage.direct_only > 0}
									<span
										class="inline-flex items-center gap-1.5 rounded-full border border-surface-200-800 bg-surface-50-950 px-3 py-1 text-xs text-surface-600-400"
									>
										<span class="w-2 h-2 rounded-full bg-blue-400"></span>
										{m.directEvidence()}
										<span class="font-semibold text-surface-800-200">{coverage.direct_only}</span>
									</span>
								{/if}
								{#if coverage.indirect_only > 0}
									<span
										class="inline-flex items-center gap-1.5 rounded-full border border-surface-200-800 bg-surface-50-950 px-3 py-1 text-xs text-surface-600-400"
									>
										<span class="w-2 h-2 rounded-full bg-amber-400"></span>
										{m.indirectEvidence()}
										<span class="font-semibold text-surface-800-200">{coverage.indirect_only}</span>
									</span>
								{/if}
								{#if coverage.both > 0}
									<span
										class="inline-flex items-center gap-1.5 rounded-full border border-surface-200-800 bg-surface-50-950 px-3 py-1 text-xs text-surface-600-400"
									>
										<span class="w-2 h-2 rounded-full bg-emerald-400"></span>
										{m.bothEvidence()}
										<span class="font-semibold text-surface-800-200">{coverage.both}</span>
									</span>
								{/if}
							</div>
						</div>
					{/if}
					<!-- Evidence status distribution -->
					{#if Object.keys(coverage.evidence_status_distribution || {}).length > 0}
						<div class="border-t border-surface-100-900 pt-4">
							<p class="text-xs text-surface-500 font-medium mb-3">
								{safeTranslate('evidenceStatusDistribution')}
							</p>
							<div class="flex flex-wrap gap-2">
								{#each Object.entries(coverage.evidence_status_distribution) as [status, count]}
									<span
										class="inline-flex items-center gap-1.5 rounded-full border border-surface-200-800 bg-surface-50-950 px-3 py-1 text-xs text-surface-600-400"
									>
										<span
											class="w-2 h-2 rounded-full"
											style="background-color: {evidenceStatusColors[status] || '#9ca3af'}"
										></span>
										{safeTranslate(status)}
										<span class="font-semibold text-surface-800-200">{count}</span>
									</span>
								{/each}
							</div>
						</div>
					{/if}
				{:catch}
					<p class="text-red-500 text-center py-8 text-sm">{m.anErrorOccurred()}</p>
				{/await}
			</div>
		</section>
	</div>

	<!-- Threats & Exceptions Row -->
	<div class="grid grid-cols-1 lg:grid-cols-2 gap-5">
		<!-- Threats Overview -->
		{#await data.stream.threats then threatsData}
			{#if threatsData.total_unique_threats > 0}
				<section class="rounded-xl border border-surface-200-800 bg-surface-50-950 overflow-hidden">
					<div class="border-b border-surface-100-900 px-6 py-4 flex items-center gap-2.5">
						<span
							class="flex items-center justify-center w-7 h-7 rounded-md bg-amber-50 text-amber-500 dark:bg-amber-950 dark:text-amber-300"
						>
							<i class="fa-solid fa-triangle-exclamation text-xs"></i>
						</span>
						<h2 class="text-sm font-semibold text-surface-800-200 tracking-tight">
							{m.threatsOverview()}
						</h2>
						<span
							class="ml-auto inline-flex items-center rounded-full bg-amber-50 border border-amber-200 px-2.5 py-0.5 text-xs font-semibold text-amber-700 dark:bg-amber-950 dark:border-amber-800 dark:text-amber-300"
						>
							{threatsData.total_unique_threats}
						</span>
					</div>
					<div class="p-6">
						{#if threatsData.graph?.nodes}
							{@const sorted = [...threatsData.graph.nodes].sort(
								(a: any, b: any) => b.value - a.value
							)}
							<div class="h-56">
								<BarChart
									name="threats_overview"
									labels={sorted.map((t: any) => safeTranslate(t.name))}
									values={sorted.map((t: any) => t.value)}
									horizontal={true}
									title={safeTranslate('affectedRequirements')}
								/>
							</div>
						{/if}
					</div>
				</section>
			{/if}
		{/await}

		<!-- Exceptions Overview -->
		{#await data.stream.exceptions then exceptionsData}
			{#if exceptionsData.total > 0}
				<section class="rounded-xl border border-surface-200-800 bg-surface-50-950 overflow-hidden">
					<div class="border-b border-surface-100-900 px-6 py-4 flex items-center gap-2.5">
						<span
							class="flex items-center justify-center w-7 h-7 rounded-md bg-purple-50 text-purple-500 dark:bg-purple-950 dark:text-purple-300"
						>
							<i class="fa-solid fa-file-shield text-xs"></i>
						</span>
						<h2 class="text-sm font-semibold text-surface-800-200 tracking-tight">
							{m.exceptionsOverview()}
						</h2>
						<span
							class="ml-auto inline-flex items-center rounded-full bg-purple-50 border border-purple-200 px-2.5 py-0.5 text-xs font-semibold text-purple-700 dark:bg-purple-950 dark:border-purple-800 dark:text-purple-300"
						>
							{exceptionsData.total}
						</span>
					</div>
					<div class="p-6">
						<div class="grid grid-cols-2 gap-4">
							<div class="h-48">
								{#if Object.keys(exceptionsData.status_distribution).length > 0}
									{@const statusEntries = Object.entries(exceptionsData.status_distribution)}
									<DonutChart
										name="exception_status"
										values={statusEntries.map(([k, v]) => ({
											name: safeTranslate(k),
											value: v
										}))}
									/>
								{:else}
									<div class="flex items-center justify-center h-full text-sm text-surface-500">
										{m.nothingToShowYet()}
									</div>
								{/if}
							</div>
							<div class="h-48">
								{#if Object.keys(exceptionsData.severity_distribution).length > 0}
									{@const sevEntries = Object.entries(exceptionsData.severity_distribution)}
									<BarChart
										name="exception_severity"
										labels={sevEntries.map(([k]) => safeTranslate(k))}
										values={sevEntries.map(([, v]) => v)}
										title={safeTranslate('severity')}
									/>
								{:else}
									<div class="flex items-center justify-center h-full text-sm text-surface-500">
										{m.nothingToShowYet()}
									</div>
								{/if}
							</div>
						</div>
					</div>
				</section>
			{/if}
		{/await}
	</div>

	<!-- Implementation Groups Breakdown -->
	<section class="rounded-xl border border-surface-200-800 bg-surface-50-950 overflow-hidden">
		<div class="border-b border-surface-100-900 px-6 py-4 flex items-center gap-2.5">
			<span
				class="flex items-center justify-center w-7 h-7 rounded-md bg-orange-50 text-orange-500 dark:bg-orange-950 dark:text-orange-300"
			>
				<i class="fa-solid fa-cubes text-xs"></i>
			</span>
			<h2 class="text-sm font-semibold text-surface-800-200 tracking-tight">
				{m.implementationGroupsBreakdown()}
			</h2>
		</div>
		<div class="p-6">
			{#await data.stream.igBreakdown}
				<div class="flex items-center justify-center h-64"><LoadingSpinner /></div>
			{:then igData}
				<!-- Groups out of the audit's scope are left out once some are selected -->
				{@const groups = igData.groups?.some((g: any) => g.selected)
					? igData.groups.filter((g: any) => g.selected && g.total_assessable > 0)
					: igData.groups}
				{#if groups && groups.length > 0}
					{@const chartInfo = (() => {
						const chartData = groups.map((g: any) => RESULT_KEYS.map((k) => g.results[k] || 0));
						const names = groups.map((g: any) => g.name || g.ref_id);
						return { data: chartData, names };
					})()}
					<div class="h-[350px]">
						<StackedBarsNormalized
							name="ig_breakdown"
							data={chartInfo.data}
							names={chartInfo.names}
							uuids={[]}
							colors={RESULT_COLORS}
							seriesNames={RESULT_KEYS.map((k) => safeTranslate(k))}
						/>
					</div>
					<div class="mt-5 border-t border-surface-100-900 pt-5">
						<table class="w-full text-sm">
							<thead>
								<tr class="text-xs text-surface-500">
									<th class="pb-2 pr-4 text-left font-medium">{m.name()}</th>
									<th class="pb-2 pr-4 text-right font-medium">{m.assessable()}</th>
									<th class="pb-2 pr-4 text-right font-medium">{m.progress()}</th>
									{#if data.compliance_assessment.show_documentation_score}
										<th class="pb-2 pr-4 text-right font-medium">{m.maturity()}</th>
									{/if}
									<th class="pb-2 pr-4 text-right font-medium">{m.lowestScore()}</th>
									<th class="pb-2 pr-4 text-right font-medium">{m.target()}</th>
									<ScorePair>
										{#snippet implementation()}
											<th class="pb-2 pr-4 text-right font-medium">{m.implementationScore()}</th>
										{/snippet}
										{#snippet documentation()}
											{#if data.compliance_assessment.show_documentation_score}
												<th class="pb-2 pr-4 text-right font-medium">{m.documentationScore()}</th>
											{/if}
										{/snippet}
									</ScorePair>
								</tr>
							</thead>
							<tbody>
								{#each groups as group, i}
									<tr
										class="border-t border-surface-100-900 {i % 2 === 0
											? 'bg-surface-50-950/50'
											: ''}"
									>
										<td class="py-2.5 pr-4 text-surface-700-300">
											{#if group.requirements?.length}
												<button
													type="button"
													class="inline-flex items-center gap-2 hover:text-primary-600"
													aria-expanded={!!openGroups[group.ref_id]}
													onclick={() => (openGroups[group.ref_id] = !openGroups[group.ref_id])}
												>
													<i
														class="fa-solid fa-chevron-right text-[10px] transition-transform {openGroups[
															group.ref_id
														]
															? 'rotate-90'
															: ''}"
													></i>
													{group.name || group.ref_id}
												</button>
											{:else}
												{group.name || group.ref_id}
											{/if}
										</td>
										<td class="py-2.5 pr-4 text-right tabular-nums text-surface-600-400"
											>{group.total_assessable}</td
										>
										<td class="py-2.5 pr-4 text-right">
											<div class="inline-flex items-center gap-1.5 text-xs text-surface-600-400">
												<div class="w-12 h-1.5 rounded-full bg-surface-100-900 overflow-hidden">
													<div
														class="h-full rounded-full bg-indigo-400"
														style="width: {group.progress_percent}%"
													></div>
												</div>
												<span class="tabular-nums">{group.progress_percent}%</span>
											</div>
										</td>
										{#if data.compliance_assessment.show_documentation_score}
											<td class="py-2.5 pr-4 text-right">
												{#if group.maturity_score !== null}
													<span
														class="inline-flex items-center justify-center min-w-[2.5rem] rounded-full {chip(
															'bg-violet-50 text-violet-700 dark:bg-violet-950 dark:text-violet-300',
															group.maturity_score,
															group.target_score
														)} text-xs font-medium px-2 py-0.5">{shown(group.maturity_score)}</span
													>
												{:else}
													<span class="text-surface-400">&mdash;</span>
												{/if}
											</td>
										{/if}
										<td class="py-2.5 pr-4 text-right">
											{#if group.min_maturity_score != null}
												<span
													class="inline-flex items-center justify-center min-w-[2.5rem] rounded-full {chip(
														'bg-surface-100-900 text-surface-700-300',
														group.min_maturity_score,
														group.target_score
													)} text-xs font-medium px-2 py-0.5"
													>{shown(group.min_maturity_score)}</span
												>
											{:else}
												<span class="text-surface-400">&mdash;</span>
											{/if}
										</td>
										<td class="py-2.5 pr-4 text-right tabular-nums text-surface-600-400"
											>{group.target_score ?? '—'}</td
										>
										<ScorePair>
											{#snippet implementation()}
												<td class="py-2.5 pr-4 text-right">
													{#if group.implementation_score !== null}
														<span
															class="inline-flex items-center justify-center min-w-[2.5rem] rounded-full {chip(
																'bg-indigo-50 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300',
																group.implementation_score,
																group.target_score
															)} text-xs font-medium px-2 py-0.5"
															>{shown(group.implementation_score)}</span
														>
													{:else}
														<span class="text-surface-400">&mdash;</span>
													{/if}
												</td>
											{/snippet}
											{#snippet documentation()}
												{#if data.compliance_assessment.show_documentation_score}
													<td class="py-2.5 pr-4 text-right">
														{#if group.documentation_score !== null}
															<span
																class="inline-flex items-center justify-center min-w-[2.5rem] rounded-full {chip(
																	'bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300',
																	group.documentation_score,
																	group.target_score
																)} text-xs font-medium px-2 py-0.5"
																>{shown(group.documentation_score)}</span
															>
														{:else}
															<span class="text-surface-400">&mdash;</span>
														{/if}
													</td>
												{/if}
											{/snippet}
										</ScorePair>
									</tr>
									{#if openGroups[group.ref_id]}
										{#each group.requirements as req}
											<tr class="border-t border-surface-100-900 text-xs">
												<td class="py-1.5 pr-4 pl-6">
													<a class="anchor" href="/requirement-assessments/{req.id}">{req.name}</a>
													{#if req.result}
														<span class="ml-1 text-surface-500">· {safeTranslate(req.result)}</span>
													{/if}
													{#if req.description}
														<span
															class="block max-w-xl truncate text-surface-500"
															title={req.description}>{req.description}</span
														>
													{/if}
												</td>
												<td></td>
												<td></td>
												{#if data.compliance_assessment.show_documentation_score}
													<td class="py-1.5 pr-4 text-right">
														{#if req.maturity_score !== null}
															<span
																class="inline-flex justify-center min-w-[2.5rem] rounded-full px-2 py-0.5 {chip(
																	'bg-violet-50 text-violet-700 dark:bg-violet-950 dark:text-violet-300',
																	req.maturity_score,
																	group.target_score
																)}">{shown(req.maturity_score)}</span
															>
														{:else}<span class="text-surface-400">&mdash;</span>{/if}
													</td>
												{/if}
												<td></td>
												<td></td>
												<ScorePair>
													{#snippet implementation()}
														<td class="py-1.5 pr-4 text-right tabular-nums"
															>{shown(req.implementation_score) ?? '—'}</td
														>
													{/snippet}
													{#snippet documentation()}
														{#if data.compliance_assessment.show_documentation_score}
															<td class="py-1.5 pr-4 text-right tabular-nums"
																>{shown(req.documentation_score) ?? '—'}</td
															>
														{/if}
													{/snippet}
												</ScorePair>
											</tr>
										{/each}
									{/if}
								{/each}
							</tbody>
						</table>
					</div>
				{:else}
					<div class="flex flex-col items-center justify-center py-12 text-surface-500">
						<i class="fa-solid fa-cubes text-3xl mb-2 opacity-30"></i>
						<p class="text-sm">{m.noImplementationGroups()}</p>
					</div>
				{/if}
			{:catch}
				<p class="text-red-500 text-center py-8 text-sm">{m.anErrorOccurred()}</p>
			{/await}
		</div>
	</section>

	<!-- Mapping Projection -->
	<section class="rounded-xl border border-surface-200-800 bg-surface-50-950 overflow-hidden">
		<div class="border-b border-surface-100-900 px-6 py-4 flex items-center gap-2.5">
			<span
				class="flex items-center justify-center w-7 h-7 rounded-md bg-rose-50 text-rose-500 dark:bg-rose-950 dark:text-rose-300"
			>
				<i class="fa-solid fa-diagram-project text-xs"></i>
			</span>
			<h2 class="text-sm font-semibold text-surface-800-200 tracking-tight">
				{m.mappingProjection()}
			</h2>
		</div>
		<div class="p-6">
			{#await data.stream.mappingProjection}
				<div class="flex items-center justify-center h-48"><LoadingSpinner /></div>
			{:then frameworks}
				{#if frameworks && frameworks.length > 0}
					<div class="space-y-3">
						{#each frameworks as fw}
							<div class="rounded-lg border border-surface-100-900 bg-surface-50-950/50 p-4">
								<div class="flex items-center justify-between mb-2.5">
									<span class="text-sm font-medium text-surface-700-300">{fw.str}</span>
									<span class="text-xs text-surface-500 tabular-nums font-medium"
										>{fw.assessable_requirements_count} {m.assessable()}</span
									>
								</div>
								{#if fw.assessable_requirements_count > 0}
									{@const results = fw.results || {}}
									{@const inferred = Object.values(results).reduce(
										(a: number, b: any) => a + (b as number),
										0
									)}
									<!-- share of all assessable requirements, so partial coverage stays visible -->
									{@const total = Math.max(fw.assessable_requirements_count, inferred)}
									{@const unmappedPct = ((total - inferred) / total) * 100}
									<div class="flex h-5 rounded-md overflow-hidden gap-px">
										{#each RESULT_KEYS as key}
											{@const count = results[key] || 0}
											{@const pct = (count / total) * 100}
											{#if pct > 0}
												<div
													class="flex items-center justify-center text-[10px] font-medium transition-[width] first:rounded-l-md last:rounded-r-md"
													style="width: {pct}%; background-color: {complianceResultColorMap[
														key
													]}; {key === 'not_applicable'
														? 'color: white;'
														: 'color: rgba(0,0,0,0.5);'}"
													title="{safeTranslate(key)}: {count} ({pct.toFixed(1)}%)"
												>
													{#if pct > 8}{Math.round(pct)}%{/if}
												</div>
											{/if}
										{/each}
										{#if unmappedPct > 0}
											<div
												class="flex items-center justify-center text-[10px] font-medium text-surface-500 bg-surface-100-900 last:rounded-r-md"
												style="width: {unmappedPct}%"
												title="{m.unmapped()}: {total - inferred} ({unmappedPct.toFixed(1)}%)"
											>
												{#if unmappedPct > 8}{m.unmapped()} {Math.round(unmappedPct)}%{/if}
											</div>
										{/if}
									</div>
									<!-- visible text, so the split doesn't live only in hover titles -->
									<div class="mt-1 text-xs text-surface-500 tabular-nums">
										{m.mapped()}: {inferred} · {m.unmapped()}: {total - inferred} ({Math.round(
											unmappedPct
										)}%)
									</div>
								{/if}
							</div>
						{/each}
					</div>
				{:else}
					<div class="flex flex-col items-center justify-center py-12 text-surface-500">
						<i class="fa-solid fa-diagram-project text-3xl mb-2 opacity-30"></i>
						<p class="text-sm">{m.noMappingTargets()}</p>
					</div>
				{/if}
			{:catch}
				<p class="text-red-500 text-center py-8 text-sm">{m.anErrorOccurred()}</p>
			{/await}
		</div>
	</section>
</div>
