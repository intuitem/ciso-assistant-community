<script lang="ts">
	import { formatMetricNumber } from '#lib/utils/metrics.js';
	import { sampleMoment } from '#lib/utils/derived-metrics.js';
	import { escapeHtml } from '#lib/utils/helpers.js';
	import { onMount } from 'svelte';
	import { formatDate } from '#lib/utils/datetime.js';
	import { getLocale } from '#paraglide/runtime.js';

	import { mountThemeAwareChart } from '#lib/utils/echartsTheme.js';
	import { m } from '#paraglide/messages.js';

	interface Props {
		samples?: any[];
		metricDefinition?: any;
		width?: string;
		height?: string;
		classesContainer?: string;
	}

	let {
		samples = [],
		metricDefinition = null,
		width = 'w-full',
		height = 'h-96',
		classesContainer = ''
	}: Props = $props();

	const chart_id = `metric-sample-chart-${crypto.randomUUID()}`;
	const isQualitative = $derived(metricDefinition?.category === 'qualitative');
	const unitName = $derived(metricDefinition?.unit?.name || '');
	// Display symbol for unit (e.g., '%' instead of 'percentage')
	const unitSymbol = $derived(unitName === 'percentage' ? '%' : unitName);

	onMount(() => {
		let dispose: (() => void) | undefined;
		let active = true;
		(async () => {
			const echarts = await import('echarts');
			if (!active) return;
			const el = document.getElementById(chart_id);
			if (!el) return;
			dispose = mountThemeAwareChart(echarts, el, () => {
				// Prepare data from samples
				const chartData = samples
					.map((sample) => {
						try {
							const value =
								typeof sample.value === 'string' ? JSON.parse(sample.value) : sample.value;
							if (isQualitative) {
								// For qualitative: extract choice_index
								return [sampleMoment(sample), value?.choice_index ?? null];
							} else {
								// For quantitative: extract result
								return [sampleMoment(sample), value?.result ?? null];
							}
						} catch {
							return [sampleMoment(sample), null];
						}
					})
					.filter((item) => item[1] !== null)
					.sort((a, b) => new Date(a[0]).getTime() - new Date(b[0]).getTime());

				// Get choice names for qualitative metrics
				const choiceNames = isQualitative
					? metricDefinition?.choices_definition?.map((c) => c.name)
					: [];

				const option = {
					grid: {
						top: 40,
						right: 40,
						bottom: 60,
						left: 60
					},
					tooltip: {
						trigger: 'axis',
						formatter: function (params) {
							const date = formatDate(new Date(params[0].value[0]), true, getLocale());
							const value = params[0].value[1];
							let displayValue = isQualitative
								? value
								: formatMetricNumber(value, metricDefinition);

							if (isQualitative && choiceNames && choiceNames[value - 1]) {
								displayValue = `${value}. ${choiceNames[value - 1]}`;
							} else if (!isQualitative && unitSymbol) {
								displayValue =
									unitName === 'percentage' ? `${displayValue}%` : `${displayValue} ${unitSymbol}`;
							}

							// ECharts renders the tooltip as HTML: level names and units
							// are text people typed (a formula's results, a definition's
							// levels), so they are escaped, never markup.
							return `${escapeHtml(date)}<br/>${params[0].marker}${escapeHtml(params[0].seriesName)}: ${escapeHtml(displayValue)}`;
						}
					},
					xAxis: {
						type: 'time',
						axisLabel: {
							hideOverlap: true,
							formatter: function (value) {
								return formatDate(new Date(value), false, getLocale());
							}
						}
					},
					yAxis: {
						type: 'value',
						name: isQualitative ? m.choiceLevel() : unitSymbol,
						nameLocation: 'middle',
						nameGap: 50,
						...(isQualitative && choiceNames.length > 0
							? {
									min: 1,
									max: choiceNames.length,
									interval: 1,
									axisLabel: {
										formatter: function (value) {
											return choiceNames[value - 1] ? `${value}. ${choiceNames[value - 1]}` : '';
										}
									}
								}
							: {
									min: 0
								})
					},
					series: [
						{
							name: m.value(),
							type: 'line',
							smooth: true,
							symbol: 'circle',
							symbolSize: 8,
							areaStyle: {
								opacity: 0.3,
								color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
									{
										offset: 0,
										color: 'rgb(59, 130, 246)'
									},
									{
										offset: 1,
										color: 'rgba(59, 130, 246, 0.1)'
									}
								])
							},
							lineStyle: {
								width: 2,
								color: 'rgb(59, 130, 246)'
							},
							itemStyle: {
								color: 'rgb(59, 130, 246)'
							},
							data: chartData
						}
					]
				};

				return option;
			});
		})();
		return () => {
			active = false;
			dispose?.();
		};
	});
</script>

{#if samples.length > 0}
	<div id={chart_id} class="{height} {width} {classesContainer}"></div>
{:else}
	<div class="flex items-center justify-center {height} {width} bg-surface-50-950 rounded-lg">
		<p class="text-surface-600-400 text-sm">{m.noDataAvailable()}</p>
	</div>
{/if}
