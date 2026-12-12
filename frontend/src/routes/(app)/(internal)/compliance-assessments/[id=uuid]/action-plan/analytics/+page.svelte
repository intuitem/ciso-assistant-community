<script lang="ts">
	import AppliedControlsAnalyticsDrillDown from '#lib/components/DataViz/AppliedControlsAnalyticsDrillDown.svelte';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import { m } from '#paraglide/messages.js';
	import type { PageData } from './$types';

	interface Props {
		data: PageData;
	}

	let { data }: Props = $props();

	const planPath = $derived(`/compliance-assessments/${data.compliance_assessment.id}/action-plan`);
</script>

<div class="p-4 space-y-4">
	<div class="flex items-center gap-3">
		<Anchor href={planPath} class="btn preset-outlined-surface-500">
			<i class="fa-solid fa-arrow-left mr-2" aria-hidden="true"></i>{m.actionPlan()}
		</Anchor>
		<div>
			<h1 class="text-2xl font-bold text-surface-900-100">{m.appliedControlsAnalytics()}</h1>
			<p class="text-sm text-surface-600-400">
				{data.compliance_assessment.name}
				{#if data.compliance_assessment.version}
					- {data.compliance_assessment.version}
				{/if}
			</p>
		</div>
	</div>

	<AppliedControlsAnalyticsDrillDown analyticsData={data.analytics} tableFilterPath={planPath} />
</div>
