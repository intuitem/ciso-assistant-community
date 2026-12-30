<script lang="ts">
	import { escapeHtml } from '#lib/utils/helpers.js';
	import { onMount } from 'svelte';

	import { isCompactViewport, mountThemeAwareChart } from '#lib/utils/echartsTheme.js';
	import { safeTranslate } from '#lib/utils/i18n.js';

	interface SankeyNode {
		name: string;
	}

	interface SankeyLink {
		source: number;
		target: number;
		value: number;
	}

	interface Props {
		width?: string;
		height?: string;
		classesContainer?: string;
		title?: string;
		name?: string;
		nodes: SankeyNode[];
		links: SankeyLink[];
	}

	let {
		width = 'w-auto',
		height = 'h-full',
		classesContainer = '',
		title = '',
		name = 'gdpr_sankey',
		nodes = [],
		links = []
	}: Props = $props();

	// Translate node names - handle "Processing: name", "LegalBasis: basis" patterns
	const translatedNodes = nodes.map((node) => {
		if (node.name) {
			const parts = node.name.split(': ');
			if (parts.length === 2) {
				const [prefix, value] = parts;
				// For Legal basis, use camelCase key for translation
				if (prefix === 'LegalBasis') {
					const translatedPrefix = safeTranslate('legalBasis');
					const translatedValue = safeTranslate(value.toLowerCase());
					return { ...node, name: `${translatedPrefix}: ${translatedValue}` };
				}
				// For Processing, translate prefix
				const translatedPrefix = safeTranslate(prefix.toLowerCase());
				return { ...node, name: `${translatedPrefix}: ${value}` };
			}
			// No prefix - translate directly (for PD categories)
			const translatedName = safeTranslate(node.name.toLowerCase());
			return { ...node, name: translatedName };
		}
		return node;
	});

	const chart_id = `${name}_div`;

	onMount(() => {
		let dispose: (() => void) | undefined;
		let active = true;
		(async () => {
			const echarts = await import('echarts');
			if (!active) return;
			const el = document.getElementById(chart_id);
			if (!el) return;
			dispose = mountThemeAwareChart(echarts, el, () => {
				const compact = isCompactViewport();
				// Small screens: each label has to fit the gap between two node columns.
				const gap = (el.clientWidth - 16 - 3 * 12) / 2;
				const compactLabel = (share: number, position = 'right') =>
					compact ? { label: { position, width: Math.max(gap * share - 8, 40) } } : {};
				const option = {
					title: {
						text: title,
						left: 'center',
						textStyle: {
							fontSize: 16,
							fontWeight: 'bold'
						}
					},
					tooltip: {
						trigger: 'item',
						triggerOn: 'mousemove',
						formatter: function (params) {
							if (params.dataType === 'edge') {
								// For links/flows, get node names by index
								const sourceNode = translatedNodes[params.data.source];
								const targetNode = translatedNodes[params.data.target];
								return `${escapeHtml(sourceNode.name)} → ${escapeHtml(targetNode.name)}<br/>Count: ${params.value}`;
							} else {
								// For nodes, show the node name and its total count
								return `${escapeHtml(params.name)}<br/>Count: ${params.value}`;
							}
						}
					},
					series: [
						{
							type: 'sankey',
							top: title ? 48 : 16,
							bottom: 16,
							...(compact
								? {
										left: 8,
										right: 8,
										label: {
											fontSize: 10,
											overflow: 'truncate',
											// The column already tells the kind of node: drop the "Processing: " prefix.
											formatter: (params: { name: string }) => params.name.replace(/^[^:]*: /, '')
										}
									}
								: {}),
							data: translatedNodes,
							links: links,
							emphasis: {
								focus: 'adjacency'
							},
							lineStyle: {
								color: 'gradient',
								curveness: 0.5
							},
							layoutIterations: 10,
							orient: 'horizontal',
							draggable: true,
							focusNodeAdjacency: true,
							nodeWidth: compact ? 12 : 30,
							nodeGap: compact ? 10 : 15,
							levels: [
								{
									depth: 0,
									...compactLabel(1),
									itemStyle: {
										color: '#3B82F6' // Personal Data - Blue
									}
								},
								{
									depth: 1,
									...compactLabel(0.5),
									itemStyle: {
										color: '#8B5CF6' // Processing - Purple
									}
								},
								{
									depth: 2,
									...compactLabel(0.5, 'left'),
									itemStyle: {
										color: '#10B981' // Legal Basis - Green
									}
								}
							]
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

<div
	id={chart_id}
	class="{height} {width} {classesContainer}"
	style="width: 100%; height: 100%;"
></div>
