<script lang="ts">
	import { onMount } from 'svelte';
	import { complianceResultColorMap as c } from '#lib/utils/constants.js';
	import { escapeHtml } from '#lib/utils/helpers.js';
	import { isCompactViewport, mountThemeAwareChart } from '#lib/utils/echartsTheme.js';
	import { m } from '#paraglide/messages.js';
	interface Props {
		name?: string;
		width?: string;
		height?: string;
		classesContainer?: string;
		data: any;
		names: any;
		uuids: any;
		title?: string;
		colors?: string[];
		seriesNames?: string[];
	}

	let {
		name = 'stacked',
		width = 'w-auto',
		height = 'h-full',
		classesContainer = '',
		data,
		names,
		uuids,
		title = '',
		colors = [
			c.not_assessed,
			c.partially_compliant,
			c.non_compliant,
			c.compliant,
			c.not_applicable
		],
		seriesNames = [
			'not assessed',
			'partially compliant',
			'non compliant',
			'compliant',
			'not applicable'
		]
	}: Props = $props();

	function truncateString(maxLength: number) {
		return (name) => (name.length > maxLength ? name.substring(0, maxLength) + '...' : name);
	}

	const chart_id = `${name}_stacked_div`;

	onMount(() => {
		let dispose: (() => void) | undefined;
		let active = true;
		(async () => {
			const echarts = await import('echarts');
			if (!active) return;
			const el = document.getElementById(chart_id);
			if (!el) return;

			const rawData = data;
			const auditTotals = rawData.map((audit) => audit.reduce((sum, val) => sum + val, 0));

			const grid = {
				left: 150,
				right: 10,
				top: 80,
				bottom: 50
			};

			// Map the internal names to translated labels
			const getSeriesLabel = (name: string) => {
				switch (name) {
					case 'not assessed':
						return m.notAssessed();
					case 'partially compliant':
						return m.partiallyCompliant();
					case 'non compliant':
						return m.nonCompliant();
					case 'compliant':
						return m.compliant();
					case 'not applicable':
						return m.notApplicable();
					default:
						return name;
				}
			};

			const series = seriesNames.map((name, categoryIdx) => {
				return {
					name,
					type: 'bar',
					stack: 'total',
					barWidth: '70%',
					label: {
						show: true,
						formatter: (params) => {
							const percentage = Math.round(params.value * 100);
							// Narrow parts have no room for it on a small screen: the tooltip has them all.
							return percentage < (isCompactViewport() ? 12 : 1) ? '' : percentage + '%';
						}
					},
					data: rawData.map((audit, auditIdx) =>
						auditTotals[auditIdx] <= 0 ? 0 : audit[categoryIdx] / auditTotals[auditIdx]
					)
				};
			});

			dispose = mountThemeAwareChart(
				echarts,
				el,
				() => ({
					color: colors,
					title: { text: title },
					legend: {
						selectedMode: false,
						formatter: (name) => getSeriesLabel(name),
						top: 35,
						left: 'center'
					},
					grid,
					xAxis: {
						type: 'value',
						show: false
					},
					yAxis: {
						type: 'category',
						name: '',
						data: names.map(truncateString(20)),
						axisTick: {
							show: false
						},
						axisLine: {
							show: false
						}
					},
					series,
					tooltip: {
						trigger: 'axis',
						axisPointer: {
							type: 'shadow'
						},
						formatter: (params: any[]) => {
							// Find the index of the hovered item and show full name
							const index = params[0].dataIndex;
							const lines = isCompactViewport()
								? params
										.filter((part) => part.value > 0)
										.map(
											(part) =>
												`<br/>${part.marker}${escapeHtml(getSeriesLabel(part.seriesName))}: ${Math.round(part.value * 100)}%`
										)
								: [];
							return escapeHtml(names[index]) + lines.join('');
						}
					}
				}),
				{
					onChart: (chart) => {
						chart.on('click', function (params) {
							const index = params.dataIndex;
							if (index !== undefined && uuids && uuids[index]) {
								window.open(`/compliance-assessments/${uuids[index]}`, '_blank');
							}
						});
					}
				}
			);
		})();
		return () => {
			active = false;
			dispose?.();
		};
	});
</script>

{#if data.length > 0}
	<div id={chart_id} class="{width} {height} {classesContainer}"></div>
{:else}
	<div class="flex justify-center items-center h-full">
		<div class="font-semibold">
			{m.nothingToShowYet()}
		</div>
	</div>
{/if}
