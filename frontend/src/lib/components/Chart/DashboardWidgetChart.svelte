<script lang="ts">
	import { sampleMoment } from '#lib/utils/derived-metrics.js';
	import { escapeHtml, roundScore } from '#lib/utils/helpers.js';
	import { onMount } from 'svelte';
	import { formatDate } from '#lib/utils/datetime.js';
	import { getLocale } from '#paraglide/runtime.js';

	import { isCompactViewport, mountThemeAwareChart } from '#lib/utils/echartsTheme.js';
	import { m } from '#paraglide/messages.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { resolveBreakdownColor } from '#lib/utils/constants.js';
	import { directionOf, formatMetricNumber } from '#lib/utils/metrics.js';
	import MarkdownRenderer from '../MarkdownRenderer.svelte';
	import BreakdownSmallMultiples from './BreakdownSmallMultiples.svelte';

	interface Props {
		widget: any;
		samples?: any[];
		builtinSamples?: any[]; // For builtin metrics
		height?: string;
	}

	let { widget, samples = [], builtinSamples = [], height = 'h-full' }: Props = $props();

	// Determine if this is a builtin metric widget
	const isBuiltinMetric = $derived(widget.is_builtin_metric || !!widget.target_content_type);

	const chartId = $derived(`widget-chart-${widget.id}`);
	const metricDefinition = $derived(widget.metric_instance?.metric_definition);
	const isQualitative = $derived(
		isBuiltinMetric ? false : metricDefinition?.category === 'qualitative'
	);

	// For builtin metrics, determine unit based on metric type
	const builtinMetricType = $derived(
		isBuiltinMetric ? getBuiltinMetricType(widget.metric_key) : null
	);

	// Check if this is a breakdown metric
	const isBreakdownMetric = $derived(builtinMetricType === 'breakdown');

	const unitName = $derived(
		isBuiltinMetric
			? builtinMetricType === 'percentage'
				? 'percentage'
				: ''
			: metricDefinition?.unit?.name || ''
	);
	// Units that should not be displayed (dimensionless or implicit)
	const HIDDEN_UNITS = ['score', 'count'];
	// Display symbol for unit (e.g., '%' instead of 'percentage', hide 'score'/'count')
	const unitSymbol = $derived(
		unitName === 'percentage' ? '%' : HIDDEN_UNITS.includes(unitName) ? '' : unitName
	);
	const targetValue = $derived(widget.metric_instance?.target_value);
	// Three-way: a metric without a direction gets no good or bad colour.
	const direction = $derived(directionOf(metricDefinition));

	// Helper to determine builtin metric type
	function getBuiltinMetricType(metricKey: string): string {
		if (!metricKey) return 'number';
		if (metricKey === 'progress' || metricKey.endsWith('_progress')) return 'percentage';
		if (metricKey.endsWith('_breakdown')) return 'breakdown';
		return 'number';
	}

	// Threshold-based color resolution for scalar widgets (kpi_card, gauge).
	// widget_config.thresholds is an array of {op, value, color} evaluated in order; first match wins.
	// Supported ops: '<', '<=', '>', '>=', '==', '!='. Non-numeric values bypass thresholds.
	type Threshold = { op: string; value: number; color: string };
	function resolveThresholdColor(rawValue: unknown): string | null {
		const thresholds = (widget?.widget_config?.thresholds ?? []) as Threshold[];
		if (!Array.isArray(thresholds) || thresholds.length === 0) return null;
		const v = typeof rawValue === 'number' ? rawValue : Number(rawValue);
		if (!Number.isFinite(v)) return null;
		for (const t of thresholds) {
			if (!t || typeof t.value !== 'number' || typeof t.color !== 'string') continue;
			const matches =
				(t.op === '<' && v < t.value) ||
				(t.op === '<=' && v <= t.value) ||
				(t.op === '>' && v > t.value) ||
				(t.op === '>=' && v >= t.value) ||
				(t.op === '==' && v === t.value) ||
				(t.op === '!=' && v !== t.value);
			if (matches) return t.color;
		}
		return null;
	}

	// Format breakdown key for display (e.g., 'non_compliant' -> 'Non Compliant')
	function formatBreakdownKey(key: string): string {
		// Try to translate the key first
		const translated = safeTranslate(key);
		if (translated !== key) return translated;
		// Fall back to formatting the key
		return key.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
	}

	// Format value with unit
	function formatValueWithUnit(value: number | string): string {
		const shown = isBuiltinMetric ? String(value) : formatMetricNumber(value, metricDefinition);
		if (unitName === 'percentage') return `${shown}%`;
		if (unitSymbol) return `${shown} ${unitSymbol}`;
		return shown;
	}

	// Prepare chart data from samples (custom metrics)
	const customChartData = $derived(
		samples
			.map((sample) => {
				try {
					const value = typeof sample.value === 'string' ? JSON.parse(sample.value) : sample.value;
					if (isQualitative) {
						return [sampleMoment(sample), value?.choice_index ?? null];
					} else {
						return [sampleMoment(sample), value?.result ?? null];
					}
				} catch {
					return [sampleMoment(sample), null];
				}
			})
			.filter((item) => item[1] !== null)
			.sort((a, b) => new Date(a[0]).getTime() - new Date(b[0]).getTime())
	);

	// Prepare chart data from builtin metric samples
	const builtinChartData = $derived(
		builtinSamples
			.map((sample) => {
				const metricKey = widget.metric_key;
				const metrics = sample.metrics || {};
				const value = metrics[metricKey];
				// For breakdown metrics, we can't display as a single value chart
				// Instead, return the date and the full breakdown object
				if (builtinMetricType === 'breakdown') {
					return [sample.date, value ?? {}];
				}
				return [sample.date, value ?? null];
			})
			.filter((item) => item[1] !== null)
			.sort((a, b) => new Date(a[0]).getTime() - new Date(b[0]).getTime())
	);

	// Combined chart data based on metric type. Audit scores are stored
	// unrounded: thresholds and the trend read the raw values, what is shown is
	// rounded like on the audit.
	const rawChartData = $derived(isBuiltinMetric ? builtinChartData : customChartData);
	const chartData = $derived(
		isBuiltinMetric
			? rawChartData.map(([date, value]) => [
					date,
					typeof value === 'number' ? roundScore(value) : value
				])
			: rawChartData
	);
	const rawLatestValue = $derived(
		rawChartData.length > 0 ? rawChartData[rawChartData.length - 1][1] : null
	);

	// Get choice names for qualitative metrics
	const choiceNames = $derived(
		isQualitative ? metricDefinition?.choices_definition?.map((c: any) => c.name) || [] : []
	);

	// Get latest value for KPI/Gauge
	const latestValue = $derived(chartData.length > 0 ? chartData[chartData.length - 1][1] : null);

	// Threshold-resolved color for the latest scalar value (null when no threshold matches)
	const thresholdColor = $derived(resolveThresholdColor(rawLatestValue));

	// For breakdown metrics, get the latest breakdown data
	const latestBreakdown = $derived(
		isBreakdownMetric && chartData.length > 0 ? chartData[chartData.length - 1][1] : null
	);

	// Get all unique keys from breakdown data (for consistent legend/series)
	const breakdownKeys = $derived(() => {
		if (!isBreakdownMetric) return [];
		const keys = new Set<string>();
		for (const [, breakdown] of chartData) {
			if (breakdown && typeof breakdown === 'object') {
				Object.keys(breakdown).forEach((k) => keys.add(k));
			}
		}
		return Array.from(keys).sort();
	});

	// Prepare pie chart data from latest breakdown — color per-slice via the semantic resolver
	const pieChartData = $derived(
		latestBreakdown && typeof latestBreakdown === 'object'
			? Object.entries(latestBreakdown).map(([key, value], idx) => ({
					name: formatBreakdownKey(key),
					value: value as number,
					itemStyle: { color: resolveBreakdownColor(key, idx) }
				}))
			: []
	);

	// Bar and area are both composition-over-time readings, so both stack. A breakdown
	// whose series differ wildly in magnitude wants small multiples instead: one panel
	// per key on its own scale, which is the one form that survives a 16x spread.
	const breakdownCategories = $derived(
		chartData.map(([date]) => formatDate(new Date(date), false, getLocale()))
	);

	// Prepare stacked bar/area data for breakdown time series — series color via the semantic resolver
	const breakdownTimeSeriesData = $derived(() => {
		if (!isBreakdownMetric) return { categories: [], series: [] };
		const keys = breakdownKeys();
		const isArea = widget.chart_type === 'area';
		const series = keys.map((key, idx) => ({
			name: formatBreakdownKey(key),
			type: isArea ? 'line' : 'bar',
			stack: 'total',
			smooth: isArea,
			showSymbol: isArea && chartData.length <= 30,
			symbolSize: 4,
			areaStyle: isArea ? {} : undefined,
			lineStyle: isArea ? { width: 1.5 } : undefined,
			emphasis: { focus: 'series' },
			itemStyle: { color: resolveBreakdownColor(key, idx) },
			data: chartData.map(([, breakdown]) =>
				breakdown && typeof breakdown === 'object' ? breakdown[key] || 0 : 0
			)
		}));
		return { categories: breakdownCategories, series };
	});

	// One panel per breakdown key, ordered and coloured exactly as the stacked forms.
	const smallMultiplePanels = $derived(
		isBreakdownMetric
			? breakdownKeys().map((key, idx) => ({
					key,
					label: formatBreakdownKey(key),
					color: resolveBreakdownColor(key, idx),
					values: chartData.map(([, breakdown]) =>
						breakdown && typeof breakdown === 'object' ? breakdown[key] || 0 : 0
					)
				}))
			: []
	);

	let chartInstance: any = null;

	onMount(() => {
		let dispose: (() => void) | undefined;
		let active = true;
		(async () => {
			// Skip ECharts for text widgets - they render markdown, not charts
			if (widget.chart_type === 'text') {
				return;
			}
			// Skip ECharts for KPI/table with scalar values, but allow for breakdown metrics
			if (
				(widget.chart_type === 'kpi_card' || widget.chart_type === 'table') &&
				!isBreakdownMetric
			) {
				return; // These don't use ECharts for scalar values
			}
			// For breakdown table, we don't need ECharts
			if (widget.chart_type === 'table' && isBreakdownMetric) {
				return;
			}
			// Small multiples mount their own charts, one per breakdown key
			if (widget.chart_type === 'small_multiples') {
				return;
			}

			const echarts = await import('echarts');
			if (!active) return;
			const container = document.getElementById(chartId);
			if (!container) return;

			const disposeChart = mountThemeAwareChart(echarts, container, () => getChartOption(echarts), {
				onChart: (c: any) => (chartInstance = c)
			});

			// the helper only watches window resize; this also catches container-only changes
			const resizeObserver = new ResizeObserver(() => chartInstance?.resize());
			resizeObserver.observe(container);

			dispose = () => {
				resizeObserver.disconnect();
				disposeChart();
				chartInstance = null;
			};
		})();
		return () => {
			active = false;
			dispose?.();
		};
	});

	function getChartOption(echarts: any) {
		const baseGrid = {
			top: 30,
			right: 20,
			bottom: 60,
			left: 50
		};

		// What a point reads as: its level's name, or the number with its unit.
		function describeValue(value: any): string {
			if (isQualitative && choiceNames && choiceNames[value - 1]) {
				return `${value}. ${choiceNames[value - 1]}`;
			}
			return isQualitative ? String(value) : formatValueWithUnit(value);
		}

		const baseTooltip = {
			trigger: 'axis',
			formatter: function (params: any) {
				const date = formatDate(new Date(params[0].value[0]), true, getLocale());
				// Rendered as HTML by ECharts: level names and units are typed
				// text (a formula's results, a definition's levels), escaped.
				return `${escapeHtml(date)}<br/>${params[0].marker}${escapeHtml(describeValue(params[0].value[1]))}`;
			}
		};

		const baseXAxis = {
			type: 'time',
			axisLabel: {
				hideOverlap: true,
				formatter: function (value: number) {
					return formatDate(new Date(value), false, getLocale());
				},
				rotate: 45
			}
		};

		const baseYAxis = {
			type: 'value',
			name: isQualitative ? '' : unitSymbol,
			nameLocation: 'middle',
			nameGap: 40,
			...(isQualitative && choiceNames.length > 0
				? {
						min: 1,
						max: choiceNames.length,
						interval: 1,
						axisLabel: {
							formatter: function (value: number) {
								return choiceNames[value - 1] || '';
							}
						}
					}
				: { min: 0 })
		};

		// The axis is sized to the values: a target beyond them would fall off
		// the chart, dashed line and all. Stretched to a round number past it.
		function roundAbove(v: number): number {
			const step = Math.pow(10, Math.floor(Math.log10(v))) / 5;
			return Number.isFinite(step) && step > 0 ? Math.ceil((v * 1.05) / step) * step : v;
		}
		const numbers = chartData.map((d) => Number(d[1])).filter(Number.isFinite);
		const showTarget = widget.show_target && typeof targetValue === 'number';
		const targetYAxis =
			showTarget && !isQualitative && numbers.length > 0 && targetValue > Math.max(...numbers)
				? {
						...baseYAxis,
						max: unitName === 'percentage' && targetValue <= 100 ? 100 : roundAbove(targetValue)
					}
				: baseYAxis;

		// On small screens there is no room past the end of the line: put the label above it.
		const targetLabel = {
			formatter: `${m.target()}: ${targetValue}`,
			...(isCompactViewport() ? { position: 'insideEndTop' } : {})
		};

		// For breakdown metrics, render as a time series, pie or donut
		if (isBreakdownMetric) {
			const tsData = breakdownTimeSeriesData();

			// For bar/area with breakdown, plot one stacked series per key over time
			if (widget.chart_type === 'bar' || widget.chart_type === 'area') {
				const isArea = widget.chart_type === 'area';
				return {
					// On small screens the legend is a row under the chart, not a column next to it.
					grid: isCompactViewport() ? { ...baseGrid, bottom: 90 } : { ...baseGrid, right: 100 },
					tooltip: {
						trigger: 'axis',
						axisPointer: { type: isArea ? 'line' : 'shadow' },
						// Seven statuses at once: order by value so the biggest read first.
						order: 'valueDesc'
					},
					legend: {
						show: widget.show_legend !== false,
						orient: 'vertical',
						right: 10,
						top: 'center',
						type: 'scroll'
					},
					xAxis: {
						type: 'category',
						data: tsData.categories,
						boundaryGap: !isArea,
						axisLabel: { rotate: 45 }
					},
					yAxis: { type: 'value', min: 0 },
					series: tsData.series
				};
			}

			// For pie chart with breakdown, use solid pie (no hole)
			if (widget.chart_type === 'pie') {
				return {
					tooltip: {
						trigger: 'item',
						formatter: '{b}: {c} ({d}%)'
					},
					legend: {
						show: widget.show_legend !== false,
						orient: 'vertical',
						right: 10,
						top: 'center',
						type: 'scroll'
					},
					series: [
						{
							type: 'pie',
							radius: '70%',
							center: isCompactViewport() ? ['50%', '45%'] : ['40%', '50%'],
							avoidLabelOverlap: true,
							itemStyle: {
								borderRadius: 4,
								borderColor: document.documentElement.classList.contains('dark')
									? '#1e293b'
									: '#fff',
								borderWidth: 2
							},
							label: {
								show: false
							},
							emphasis: {
								label: {
									show: true,
									fontSize: 14,
									fontWeight: 'bold'
								}
							},
							labelLine: { show: false },
							data: pieChartData
						}
					]
				};
			}

			// For donut/gauge/kpi_card with breakdown, use donut chart
			if (
				widget.chart_type === 'donut' ||
				widget.chart_type === 'gauge' ||
				widget.chart_type === 'kpi_card'
			) {
				return {
					tooltip: {
						trigger: 'item',
						formatter: '{b}: {c} ({d}%)'
					},
					legend: {
						show: widget.show_legend !== false,
						orient: 'vertical',
						right: 10,
						top: 'center',
						type: 'scroll'
					},
					series: [
						{
							type: 'pie',
							radius: ['40%', '70%'],
							center: isCompactViewport() ? ['50%', '45%'] : ['40%', '50%'],
							avoidLabelOverlap: true,
							itemStyle: {
								borderRadius: 4,
								borderColor: document.documentElement.classList.contains('dark')
									? '#1e293b'
									: '#fff',
								borderWidth: 2
							},
							label: {
								show: false
							},
							emphasis: {
								label: {
									show: true,
									fontSize: 14,
									fontWeight: 'bold'
								}
							},
							labelLine: { show: false },
							data: pieChartData
						}
					]
				};
			}
		}

		switch (widget.chart_type) {
			case 'line':
				return {
					grid: baseGrid,
					tooltip: baseTooltip,
					xAxis: baseXAxis,
					yAxis: targetYAxis,
					series: [
						{
							type: 'line',
							smooth: true,
							symbol: 'circle',
							symbolSize: 6,
							lineStyle: { width: 2, color: 'rgb(59, 130, 246)' },
							itemStyle: { color: 'rgb(59, 130, 246)' },
							data: chartData,
							...(widget.show_target && targetValue != null
								? {
										markLine: {
											data: [{ yAxis: targetValue, name: m.target() }],
											lineStyle: { color: 'rgb(34, 197, 94)', type: 'dashed' },
											label: targetLabel
										}
									}
								: {})
						}
					]
				};

			case 'area':
				return {
					grid: baseGrid,
					tooltip: baseTooltip,
					xAxis: baseXAxis,
					yAxis: targetYAxis,
					series: [
						{
							type: 'line',
							smooth: true,
							symbol: 'circle',
							symbolSize: 6,
							areaStyle: {
								opacity: 0.4,
								color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
									{ offset: 0, color: 'rgb(59, 130, 246)' },
									{ offset: 1, color: 'rgba(59, 130, 246, 0.1)' }
								])
							},
							lineStyle: { width: 2, color: 'rgb(59, 130, 246)' },
							itemStyle: { color: 'rgb(59, 130, 246)' },
							data: chartData,
							...(widget.show_target && targetValue != null
								? {
										markLine: {
											data: [{ yAxis: targetValue, name: m.target() }],
											lineStyle: { color: 'rgb(34, 197, 94)', type: 'dashed' },
											label: targetLabel
										}
									}
								: {})
						}
					]
				};

			case 'bar':
				return {
					grid: baseGrid,
					tooltip: {
						trigger: 'axis',
						axisPointer: { type: 'shadow' },
						// A bar's point is the value alone, under its date as the category.
						formatter: function (params: any) {
							return `${escapeHtml(params[0].name)}<br/>${params[0].marker}${escapeHtml(describeValue(params[0].value))}`;
						}
					},
					xAxis: {
						type: 'category',
						data: chartData.map((d) => formatDate(new Date(d[0]), false, getLocale())),
						axisLabel: { rotate: 45 }
					},
					yAxis: targetYAxis,
					series: [
						{
							type: 'bar',
							data: chartData.map((d) => d[1]),
							itemStyle: {
								color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
									{ offset: 0, color: 'rgb(59, 130, 246)' },
									{ offset: 1, color: 'rgb(37, 99, 235)' }
								]),
								borderRadius: [4, 4, 0, 0]
							},
							...(widget.show_target && targetValue != null
								? {
										markLine: {
											data: [{ yAxis: targetValue, name: m.target() }],
											lineStyle: { color: 'rgb(34, 197, 94)', type: 'dashed' },
											label: targetLabel
										}
									}
								: {})
						}
					]
				};

			case 'gauge':
				// For percentage metrics, always use 100 as max; otherwise use target or 100 as fallback
				const gaugeMax = unitName === 'percentage' ? 100 : (targetValue ?? 100);
				const gaugeValue = latestValue || 0;
				// Calculate target position on the gauge (as a ratio from 0 to 1)
				const targetRatio =
					widget.show_target && targetValue != null ? targetValue / gaugeMax : null;
				const gaugeColor = thresholdColor ?? 'rgb(59, 130, 246)';
				return {
					series: [
						{
							type: 'gauge',
							startAngle: 200,
							endAngle: -20,
							min: 0,
							max: gaugeMax,
							splitNumber: 5,
							center: ['50%', '60%'],
							radius: '90%',
							itemStyle: {
								color: gaugeColor
							},
							progress: {
								show: true,
								width: 20
							},
							pointer: {
								show: true,
								length: '60%',
								width: 6
							},
							axisLine: {
								lineStyle: {
									width: 20,
									color:
										targetRatio !== null
											? [
													[targetRatio, 'rgba(200, 200, 200, 0.3)'],
													[targetRatio + 0.005, 'rgb(234, 88, 12)'], // Orange target marker
													[1, 'rgba(200, 200, 200, 0.3)']
												]
											: [[1, 'rgba(200, 200, 200, 0.3)']]
								}
							},
							axisTick: { show: false },
							splitLine: { show: false },
							axisLabel: {
								distance: 30,
								fontSize: 10
							},
							title: {
								show: true,
								offsetCenter: [0, '80%'],
								fontSize: 12
							},
							detail: {
								valueAnimation: true,
								formatter: (value: number) => formatValueWithUnit(value),
								fontSize: 20,
								offsetCenter: [0, '40%'],
								color: gaugeColor
							},
							data: [
								{
									value: gaugeValue,
									name:
										widget.show_target && targetValue != null
											? `${m.target()}: ${formatValueWithUnit(targetValue)}`
											: ''
								}
							]
						}
					]
				};

			case 'sparkline': {
				const sparkColor = thresholdColor ?? 'rgb(59, 130, 246)';
				return {
					grid: { top: 5, right: 5, bottom: 5, left: 5 },
					xAxis: { type: 'category', show: false, data: chartData.map((d) => d[0]) },
					yAxis: { type: 'value', show: false },
					series: [
						{
							type: 'line',
							smooth: true,
							symbol: 'none',
							lineStyle: { width: 2, color: sparkColor },
							areaStyle: {
								opacity: 0.2,
								color: sparkColor
							},
							data: chartData.map((d) => d[1])
						}
					]
				};
			}

			case 'donut':
				// For percentage metrics, show as actual vs remaining
				const donutValue = latestValue || 0;
				const maxValue = unitName === 'percentage' ? 100 : (targetValue ?? 100);
				const remaining = Math.max(0, maxValue - donutValue);
				return {
					tooltip: {
						trigger: 'item',
						formatter: '{b}: {c} ({d}%)'
					},
					legend: {
						show: widget.show_legend !== false,
						orient: 'horizontal',
						bottom: 10
					},
					series: [
						{
							type: 'pie',
							radius: ['40%', '70%'],
							center: ['50%', '45%'],
							avoidLabelOverlap: true,
							itemStyle: {
								borderRadius: 4,
								borderColor: document.documentElement.classList.contains('dark')
									? '#1e293b'
									: '#fff',
								borderWidth: 2
							},
							label: {
								show: false
							},
							emphasis: {
								label: {
									show: true,
									fontSize: 14,
									fontWeight: 'bold'
								}
							},
							labelLine: { show: false },
							data: [
								{ value: donutValue, name: m.actual(), itemStyle: { color: '#3b82f6' } },
								{ value: remaining, name: m.remaining(), itemStyle: { color: '#e5e7eb' } }
							]
						}
					]
				};

			default:
				return {};
		}
	}

	// Format display value (without unit, for separate styling)
	function formatValueOnly(value: any): string {
		if (value === null || value === undefined) return 'N/A';
		if (isQualitative && choiceNames[value - 1]) {
			return choiceNames[value - 1];
		}
		return isBuiltinMetric ? String(value) : formatMetricNumber(value, metricDefinition);
	}

	// Format display value with unit
	function formatValue(value: any): string {
		if (value === null || value === undefined) return 'N/A';
		if (isQualitative && choiceNames[value - 1]) {
			return choiceNames[value - 1];
		}
		return formatValueWithUnit(value);
	}
</script>

{#if widget.chart_type === 'text'}
	<!-- Text widget with markdown rendering -->
	<div class="h-full overflow-auto p-2">
		<MarkdownRenderer content={widget.text_content} />
	</div>
{:else if widget.chart_type === 'kpi_card' && !isBreakdownMetric}
	<!-- KPI Card for scalar values -->
	<div class="flex items-center justify-center h-full">
		<div class="flex items-baseline gap-3">
			<!-- Main value and unit -->
			<div class="flex items-baseline gap-1">
				<span
					class="text-4xl font-bold {thresholdColor ? '' : 'text-primary-600'}"
					style={thresholdColor ? `color: ${thresholdColor}` : ''}
					>{formatValueOnly(latestValue)}</span
				>
				{#if unitSymbol}
					<span
						class="text-2xl font-medium lowercase {thresholdColor ? '' : 'text-primary-500'}"
						style={thresholdColor ? `color: ${thresholdColor}; opacity: 0.85` : ''}
						>{safeTranslate(unitSymbol)}</span
					>
				{/if}
			</div>
			<!-- Trend indicator: a percentage change between two levels means nothing -->
			{#if chartData.length > 1 && !isQualitative}
				{@const prevValue = rawChartData[rawChartData.length - 2]?.[1]}
				{@const change = prevValue
					? (((rawLatestValue - prevValue) / prevValue) * 100).toFixed(1)
					: null}
				{@const isPositiveChange = Number(change) >= 0}
				{@const isGood =
					direction === 'none'
						? null
						: direction === 'higher'
							? isPositiveChange
							: !isPositiveChange}
				{#if change !== null}
					<div
						class="text-base font-medium px-2 py-0.5 rounded {isGood === null
							? 'text-surface-700 bg-surface-200'
							: isGood
								? 'text-green-700 bg-green-100'
								: 'text-red-700 bg-red-100'}"
					>
						{isPositiveChange ? '↑' : '↓'}
						{Math.abs(Number(change))}%
					</div>
				{/if}
			{/if}
		</div>
	</div>
	<!-- Target below, centered -->
	{#if widget.show_target && targetValue != null}
		<div class="text-sm text-surface-500 text-center -mt-2">
			{m.target()}: {formatValue(targetValue)}
		</div>
	{/if}
{:else if widget.chart_type === 'kpi_card' && isBreakdownMetric}
	<!-- KPI Card for breakdown - show as pie chart using ECharts -->
	{#if pieChartData.length > 0}
		<div id={chartId} class="w-full {height}"></div>
	{:else}
		<div class="flex items-center justify-center h-full bg-surface-50-950 rounded-lg">
			<p class="text-surface-400-600 text-sm">{m.noDataAvailable()}</p>
		</div>
	{/if}
{:else if widget.chart_type === 'table' && !isBreakdownMetric}
	<!-- Table for scalar values -->
	<div class="overflow-auto h-full">
		<table class="w-full text-sm">
			<thead class="bg-surface-50-950 sticky top-0">
				<tr>
					<th class="px-3 py-2 text-left font-medium text-surface-600-400">{m.timestamp()}</th>
					<th class="px-3 py-2 text-right font-medium text-surface-600-400">{m.value()}</th>
				</tr>
			</thead>
			<tbody class="divide-y divide-surface-100-900">
				{#each [...chartData].reverse().slice(0, 20) as [timestamp, value]}
					<tr class="hover:bg-surface-50-950">
						<td class="px-3 py-2 text-surface-600-400">
							{formatDate(new Date(timestamp), true, getLocale())}
						</td>
						<td class="px-3 py-2 text-right font-medium">
							{formatValue(value)}
						</td>
					</tr>
				{/each}
			</tbody>
		</table>
		{#if chartData.length === 0}
			<div class="flex items-center justify-center h-32 text-surface-400-600">
				{m.noDataAvailable()}
			</div>
		{/if}
	</div>
{:else if widget.chart_type === 'table' && isBreakdownMetric}
	<!-- Table for breakdown - show latest breakdown as category/count table -->
	<div class="overflow-auto h-full">
		{#if latestBreakdown && typeof latestBreakdown === 'object'}
			<table class="w-full text-sm">
				<thead class="bg-surface-50-950 sticky top-0">
					<tr>
						<th class="px-3 py-2 text-left font-medium text-surface-600-400">{m.category()}</th>
						<th class="px-3 py-2 text-right font-medium text-surface-600-400">{m.count()}</th>
					</tr>
				</thead>
				<tbody class="divide-y divide-surface-100-900">
					{#each Object.entries(latestBreakdown) as [key, count], index}
						<tr class="hover:bg-surface-50-950">
							<td class="px-3 py-2 text-surface-600-400 flex items-center gap-2">
								<span
									class="w-3 h-3 rounded-full"
									style="background-color: {resolveBreakdownColor(key, index)}"
								></span>
								{formatBreakdownKey(key)}
							</td>
							<td class="px-3 py-2 text-right font-medium">
								{count}
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		{:else}
			<div class="flex items-center justify-center h-32 text-surface-400-600">
				{m.noDataAvailable()}
			</div>
		{/if}
	</div>
{:else if widget.chart_type === 'small_multiples'}
	<!-- One panel per breakdown key, each on its own scale -->
	<div class="h-full overflow-hidden">
		<BreakdownSmallMultiples panels={smallMultiplePanels} categories={breakdownCategories} />
	</div>
{:else if samples.length > 0 || builtinSamples.length > 0}
	<!-- ECharts -->
	<div id={chartId} class="w-full {height}"></div>
{:else}
	<!-- No data -->
	<div class="flex items-center justify-center h-full bg-surface-50-950 rounded-lg">
		<p class="text-surface-400-600 text-sm">{m.noDataAvailable()}</p>
	</div>
{/if}
