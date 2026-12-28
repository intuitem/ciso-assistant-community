<script lang="ts">
	import { onMount } from 'svelte';

	import { formatDateOrDateTime } from '#lib/utils/datetime.js';
	import { isCompactViewport, mountThemeAwareChart } from '#lib/utils/echartsTheme.js';
	import { m } from '#paraglide/messages.js';
	import { getLocale } from '#paraglide/runtime.js';

	interface Props {
		name: string;
		data?: Array<[string, number]>; // Array of [date, value] pairs
		year?: number;
		title?: string;
		width?: string;
		height?: string;
		classesContainer?: string;
		colorRange?: string[];
		onDateClick?: (date: string, value: number) => void;
	}

	let {
		name,
		data = [],
		year = new Date().getFullYear(),
		title = '',
		width = 'w-full',
		height = 'h-96',
		classesContainer = '',
		colorRange = ['#ebedf0', '#D0BFDF', '#8A74BC', '#51378D', '#271D44'],
		onDateClick
	}: Props = $props();

	const chart_id = `${name}_calendar_div`;

	onMount(() => {
		let dispose: (() => void) | undefined;
		let active = true;
		(async () => {
			const echarts = await import('echarts');
			if (!active) return;
			const el = document.getElementById(chart_id);
			if (!el) return;
			dispose = mountThemeAwareChart(
				echarts,
				el,
				() => {
					const dark = document.documentElement.classList.contains('dark');
					// The busiest days stand out most: darkest on light, brightest on dark.
					const [none, ...steps] = colorRange;
					if (dark) steps.reverse();

					const now = new Date();
					const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;

					// Localized short month/day names for the calendar axis labels.
					const locale = getLocale();
					const monthNames = Array.from({ length: 12 }, (_, i) =>
						new Date(2024, i, 1).toLocaleDateString(locale, { month: 'short' })
					);
					// dayLabel.nameMap is indexed Sunday(0)..Saturday(6); 2024-01-07 is a Sunday.
					const dayNames = Array.from({ length: 7 }, (_, i) =>
						new Date(2024, 0, 7 + i).toLocaleDateString(locale, { weekday: 'short' })
					);

					const option = {
						title: {
							text: title,
							textStyle: {
								fontWeight: 'bold',
								fontSize: 16
							},
							left: 'center',
							top: 10
						},
						tooltip: {
							formatter: function (params: any) {
								const [date, value] = params.value;
								return `${formatDateOrDateTime(date, locale)}<br/>${m.activitiesCount()}: ${value}`;
							}
						},
						visualMap: {
							min: 0,
							max: 10,
							type: 'piecewise',
							orient: 'horizontal',
							left: 'center',
							top: title ? 50 : 20,
							pieces: [
								{ min: 0, max: 0, color: none },
								{ min: 1, max: 2, color: steps[0] },
								{ min: 3, max: 5, color: steps[1] },
								{ min: 6, max: 8, color: steps[2] },
								{ gte: 9, color: steps[3] }
							],
							show: false
						},
						calendar: {
							top: title ? 100 : 70,
							left: 30,
							right: 30,
							bottom: 20,
							cellSize: ['auto', 20],
							range: year,
							itemStyle: {
								borderWidth: 0.5,
								borderColor: dark ? '#1e293b' : '#fff'
							},
							yearLabel: { show: false },
							monthLabel: {
								// Narrow screens: every second month, otherwise the labels overlap.
								nameMap: isCompactViewport()
									? monthNames.map((name, i) => (i % 2 ? '' : name))
									: monthNames,
								fontSize: 12
							},
							dayLabel: {
								fontSize: 10,
								nameMap: dayNames,
								firstDay: 1
							}
						},
						series: [
							{
								type: 'heatmap',
								coordinateSystem: 'calendar',
								data
							},
							{
								type: 'effectScatter',
								// lets the tooltip and clicks reach the day underneath
								silent: true,
								coordinateSystem: 'calendar',
								data: year === new Date().getFullYear() ? [[today, 0]] : [],
								symbolSize: function (val: any) {
									return 15;
								},
								itemStyle: {
									color: 'transparent',
									borderColor: '#1f2937',
									borderWidth: 2
								},
								zlevel: 1
							}
						]
					};
					return option;
				},
				{
					// re-attached after every theme flip, since a re-init drops instance listeners
					onChart: (chart) =>
						chart.on('click', function (params: any) {
							if (params.componentType === 'series') {
								onDateClick?.(params.value[0], params.value[1]);
							}
						})
				}
			);
		})();
		return () => {
			active = false;
			dispose?.();
		};
	});
</script>

<div id={chart_id} class="{width} {height} {classesContainer}"></div>
