<script lang="ts">
	import { page } from '$app/state';
	import ModelTable from '#lib/components/ModelTable/ModelTable.svelte';
	import type { TableSource } from '#lib/components/ModelTable/types.js';
	import { m } from '#paraglide/messages.js';
	import { getModalStore, type ModalSettings } from '#lib/components/Modals/stores.js';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import ActionPlanBudgetOverview from '#lib/components/DataViz/ActionPlanBudgetOverview.svelte';

	let { data } = $props();

	const modalStore = getModalStore();

	const appliedControlsHead = {
		name: 'name',
		status: 'status',
		progress_field: 'progress',
		priority: 'priority',
		category: 'category',
		effort: 'effort',
		annual_cost: 'cost',
		control_impact: 'controlImpact',
		eta: 'eta',
		quantitative_risk_scenarios: 'scenarios',
		created_at: 'createdAt',
		updated_at: 'updatedAt'
	};

	const appliedControls: TableSource = {
		head: appliedControlsHead,
		body: [],
		meta: []
	};
</script>

<div class="bg-surface-50-950 p-2 shadow rounded-lg space-x-2 flex flex-row justify-center mb-2">
	<p class="font-semibold text-lg">
		{m.folder()}:
		<a
			class="unstyled text-primary-500 hover:text-primary-700 cursor-pointer"
			href="/folders/{data.quantitative_risk_study.folder.id}/"
			>{data.quantitative_risk_study.folder.str}</a
		>
	</p>
	<p>/</p>
	<p class="font-semibold text-lg">
		{m.quantitativeRiskStudyLabel()}:
		<a
			class="unstyled text-primary-500 hover:text-primary-700 cursor-pointer"
			href="/quantitative-risk-studies/{data.quantitative_risk_study.id}/"
			>{data.quantitative_risk_study.name}</a
		>
	</p>
</div>

<ActionPlanBudgetOverview
	budgetEndpoint={`/quantitative-risk-studies/${page.params.id}/action-plan/budget-overview`}
/>

<div class="flex flex-col space-y-4 bg-surface-50-950 p-4 shadow rounded-lg space-x-2">
	<div class="flex justify-between items-center w-full">
		<div class="flex-1">
			<p class="text-xl font-extrabold">{m.actionPlan()}</p>
			<p class="text-sm text-surface-600-400">{m.controlsFromQuantitativeRisk()}</p>
		</div>
		<div class="flex gap-2 ml-auto">
			<Anchor
				breadcrumbAction="push"
				href={`/applied-controls/flash-mode?quantitative_risk_studies=${page.params.id}&backUrl=${encodeURIComponent(page.url.pathname)}&backLabel=${encodeURIComponent(m.actionPlan())}`}
				class="btn btn-quiet h-fit"
				><i class="fa-solid fa-bolt mr-2 text-orange-500"></i> {m.flashMode()}</Anchor
			>
		</div>
	</div>

	<div class="">
		<ModelTable
			URLModel="applied-controls"
			source={appliedControls}
			search={true}
			rowsPerPage={true}
			orderBy={{ identifier: 'eta', direction: 'desc' }}
			baseEndpoint="/quantitative-risk-studies/{page.params.id}/action-plan"
			columnSelector={true}
			columnStateKey="applied-controls:quantitative-risk-action-plan"
			fields={[
				'name',
				'status',
				'progress_field',
				'priority',
				'category',
				'effort',
				'annual_cost',
				'control_impact',
				'eta',
				'quantitative_risk_scenarios'
			]}
		/>
	</div>
</div>

<!-- Modal component for problematic scenarios -->
<!-- This would be registered as a modal component in your app -->
