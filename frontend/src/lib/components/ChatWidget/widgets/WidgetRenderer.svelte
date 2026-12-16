<script lang="ts">
	import type { Component } from 'svelte';
	import type { ChatWidgetPayload } from '../types';
	import AuditCard from './AuditCard.svelte';
	import Breakdown from './Breakdown.svelte';
	import Empty from './Empty.svelte';
	import FrameworkCoverage from './FrameworkCoverage.svelte';
	import ObjectTable from './ObjectTable.svelte';
	import RiskMatrixCard from './RiskMatrixCard.svelte';
	import Stat from './Stat.svelte';
	import Timeline from './Timeline.svelte';

	// One component per widget kind. A kind without an entry renders nothing.
	const COMPONENTS: Record<string, Component<{ widget: any }>> = {
		stat: Stat,
		breakdown: Breakdown,
		object_table: ObjectTable,
		risk_matrix: RiskMatrixCard,
		audit_card: AuditCard,
		timeline: Timeline,
		framework_coverage: FrameworkCoverage,
		empty: Empty
	};

	let { widget }: { widget: ChatWidgetPayload } = $props();

	const WidgetComponent = $derived(COMPONENTS[widget.kind]);
</script>

{#if WidgetComponent}
	<WidgetComponent {widget} />
{/if}
