<script lang="ts">
	import { onMount } from 'svelte';
	import { mountThemeAwareChart, isDarkTheme, isCompactViewport } from '#lib/utils/echartsTheme.js';
	interface Props {
		classesContainer?: string;
		name?: string;
		metrics: any;
	}

	import { m } from '#paraglide/messages.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	let { classesContainer = '', name = 'metrics_tracker', metrics }: Props = $props();
	const chart_id = `${name}_div`;

	onMount(() => {
		let dispose: (() => void) | undefined;
		let active = true;
		(async () => {
			const echarts = await import('echarts');
			if (!active) return;
			const el = document.getElementById(chart_id);
			if (!el) return;

			const progressEntries = Object.entries(metrics.progress);
			const entryCount = progressEntries.length;
			const baseColors = ['#B075CC', '#91CC75', '#75BDCC', '#CC7575', '#CCBB75', '#75CC91'];
			const colors = baseColors.slice(0, entryCount);

			// Theme-managed: rebuilds on `.dark` flips so the gauge (and its arc border) tracks
			// the theme instead of freezing the dark border into a light export.
			dispose = mountThemeAwareChart(echarts, el, () => {
				const isDark = isDarkTheme();
				// Spacing depends on the viewport, so build the gauge data on every rebuild.
				const gaugeData = [];
				const compact = isCompactViewport();
				const spacingFactor = (compact ? 72 : 60) / entryCount; // Adjust spacing based on number of metrics

				progressEntries.forEach(([key, value], index) => {
					const centerPosition = (compact ? -36 : -30) + index * spacingFactor;
					const titlePosition = centerPosition - (compact ? 12 : 10);

					gaugeData.push({
						value: value,
						name: safeTranslate(key),
						title: {
							offsetCenter: ['0%', `${titlePosition}%`]
						},
						detail: {
							valueAnimation: true,
							offsetCenter: ['0%', `${centerPosition}%`]
						}
					});
				});
				return {
					color: colors,
					series: [
						{
							type: 'gauge',
							radius: '100%',
							center: ['50%', '50%'],
							startAngle: 90,
							endAngle: -270,
							pointer: {
								show: false
							},
							tooltip: {
								show: true
							},
							progress: {
								show: true,
								overlap: false,
								roundCap: true,
								clip: false,
								itemStyle: {
									borderWidth: 1,
									borderColor: isDark ? '#464646' : '#d1d5db'
								}
							},
							axisLine: {
								lineStyle: {
									width: compact ? 48 : 66
								}
							},
							splitLine: {
								show: false
							},
							axisTick: {
								show: false
							},
							axisLabel: {
								show: false
							},
							data: gaugeData,
							...(compact ? { title: { fontSize: 12 } } : {}),
							detail: {
								width: 40,
								height: 14,
								fontSize: compact ? 12 : 14,
								color: 'inherit',
								borderColor: 'inherit',
								borderRadius: 20,
								borderWidth: 1,
								...(compact ? { padding: [1, 10] } : {}),
								formatter: '{value}%'
							}
						}
					]
				};
			});
		})();

		return () => {
			active = false;
			dispose?.();
		};
	});
</script>

<div
	id={chart_id}
	class="{classesContainer} compact:max-w-full"
	style="width: 400px; height: 400px;"
></div>
