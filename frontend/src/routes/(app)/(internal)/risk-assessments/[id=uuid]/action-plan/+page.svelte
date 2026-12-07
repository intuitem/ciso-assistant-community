<script lang="ts">
	import { page } from '$app/state';
	import ModelTable from '#lib/components/ModelTable/ModelTable.svelte';
	import { tableFilterStates } from '#lib/utils/stores.js';
	import { embeddedTableFilterKey, filterStateToSearch } from '#lib/utils/tableFilterSearch.js';
	import type { TableSource } from '#lib/components/ModelTable/types.js';
	import { m } from '#paraglide/messages.js';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import ActionPlanBudgetOverview from '#lib/components/DataViz/ActionPlanBudgetOverview.svelte';
	import ScenarioSelectionBar from '#lib/components/ScenarioSelection/ScenarioSelectionBar.svelte';
	import ActionPlanScenariosCell from '#lib/components/ScenarioSelection/ActionPlanScenariosCell.svelte';
	import { goto } from '$app/navigation';
	import {
		LINK_TYPES,
		actionPlanParams,
		LINK_TYPE_PARAM,
		readLinkType,
		withParams,
		type LinkType
	} from '#lib/utils/scenarioSelection.js';

	let { data } = $props();

	const tableFilterSearch = $derived(
		filterStateToSearch(
			$tableFilterStates[embeddedTableFilterKey(`/risk-assessments/${page.params.id}/action-plan`)]
		)
	);

	const LINK_TYPE_LABELS: Record<LinkType, () => string> = {
		additional: m.linkTypeAdditional,
		existing: m.linkTypeExisting,
		all: m.linkTypeAll
	};

	const linkType = $derived(readLinkType(page.url.searchParams));
	// What the action plan is computed from: the scenario selection and the
	// measure type. The table's own control filters come on top.
	const planQuery = $derived(actionPlanParams(page.url.searchParams));

	function pickLinkType(next: LinkType) {
		const url = new URL(page.url.href);
		url.searchParams.set(LINK_TYPE_PARAM, next);
		goto(url, { replace: true, reset: false });
	}

	const appliedControlsHead = {
		ref_id: 'refId',
		name: 'name',
		status: 'status',
		progress_field: 'progress',
		priority: 'priority',
		category: 'category',
		csf_function: 'csfFunction',
		owner: 'owner',
		eta: 'eta',
		expiry_date: 'expiryDate',
		control_impact: 'controlImpact',
		effort: 'effort',
		annual_cost: 'cost',
		risk_scenarios: 'matchingScenarios',
		created_at: 'createdAt',
		updated_at: 'updatedAt'
	};

	const appliedControls: TableSource = {
		head: appliedControlsHead,
		body: [],
		meta: []
	};

	// Backend's action-plan endpoint returns controls linked via either
	// `risk_scenarios` (extra applied_controls) OR `risk_scenarios_e`
	// (existing_applied_controls), so the gate must mirror that.
	let hasAppliedControls = $derived(
		data.scenariosTable.body.some(
			(riskScenario) =>
				(riskScenario.applied_controls?.length ?? 0) > 0 ||
				(riskScenario.existing_applied_controls?.length ?? 0) > 0
		)
	);
</script>

<div class="bg-surface-50-950 p-2 shadow rounded-lg space-x-2 flex flex-row justify-center mb-2">
	<p class="font-semibold text-lg">
		{#if data.risk_assessment.perimeter}
			{m.perimeter()}:
			<a
				class="unstyled text-primary-500 hover:text-primary-700 cursor-pointer"
				href="/perimeters/{data.risk_assessment.perimeter.id}/"
				>{data.risk_assessment.perimeter.str}</a
			>
		{:else}
			{m.folder()}:
			<a
				class="unstyled text-primary-500 hover:text-primary-700 cursor-pointer"
				href="/folders/{data.risk_assessment.folder.id}/">{data.risk_assessment.folder.str}</a
			>
		{/if}
	</p>
	<p>/</p>
	<p class="font-semibold text-lg">
		{m.riskAssessment()}:
		<a
			class="unstyled text-primary-500 hover:text-primary-700 cursor-pointer"
			href="/risk-assessments/{data.risk_assessment.id}/"
			>{data.risk_assessment.name} - {data.risk_assessment.version}</a
		>
	</p>
</div>
<div class="mb-2">
	<ScenarioSelectionBar
		riskAssessmentId={page.params.id ?? ''}
		selection={data.selection}
		note={m.actionPlanSelectionNote()}
	/>
	{#if data.selectionError}
		<p class="mt-2 text-sm text-error-600" role="alert">{m.selectionError()}</p>
	{/if}
</div>
<ActionPlanBudgetOverview
	budgetEndpoint={withParams(
		`/risk-assessments/${page.params.id}/action-plan/budget-overview`,
		planQuery
	)}
/>
<div class="flex flex-col space-y-4 bg-surface-50-950 p-4 shadow rounded-lg space-x-2">
	<div class="flex justify-between items-center w-full">
		<div class="flex-1">
			<p class="text-xl font-extrabold">{m.associatedAppliedControls()}</p>
			<p class="text-sm text-surface-600-400">
				{m.actionPlanHelpText()}
			</p>
			<div
				role="group"
				aria-label={m.measureType()}
				class="inline-flex mt-3 p-0.5 gap-0.5 rounded-lg bg-surface-100-900"
				data-testid="link-type-toggle"
			>
				{#each LINK_TYPES as type (type)}
					<button
						type="button"
						aria-pressed={linkType === type}
						class="min-h-9 px-3.5 rounded-md text-sm font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-500 {linkType ===
						type
							? 'bg-surface-50-950 shadow-sm'
							: 'text-surface-600-400 hover:text-surface-950-50'}"
						onclick={() => pickLinkType(type)}
					>
						{LINK_TYPE_LABELS[type]()}
					</button>
				{/each}
			</div>
		</div>
		{#if hasAppliedControls}
			<div class="flex gap-2 ml-auto items-center">
				<Anchor
					breadcrumbAction="push"
					href={withParams(
						withParams(`/risk-assessments/${page.params.id}/action-plan/analytics`, planQuery),
						tableFilterSearch.slice(1)
					)}
					label={m.analytics()}
					class="btn btn-quiet h-fit"
					title={m.appliedControlsAnalytics()}
					aria-label={m.appliedControlsAnalytics()}
					data-testid="analytics-button"
					><i class="fa-solid fa-chart-pie mr-2 text-indigo-500" aria-hidden="true"
					></i>{m.analytics()}</Anchor
				>
				<Anchor
					breadcrumbAction="push"
					href={withParams(
						`/applied-controls/flash-mode?risk_assessments=${page.params.id}&backUrl=${encodeURIComponent(page.url.pathname + page.url.search)}&backLabel=${encodeURIComponent(m.actionPlan())}`,
						planQuery
					)}
					class="btn btn-quiet h-fit"
					><i class="fa-solid fa-bolt mr-2 text-orange-500" aria-hidden="true"></i>
					{m.flashMode()}</Anchor
				>
			</div>
		{/if}
	</div>
	<div class="">
		<ModelTable
			URLModel="applied-controls"
			source={appliedControls}
			search={true}
			rowsPerPage={true}
			orderBy={{ identifier: 'eta', direction: 'desc' }}
			baseEndpoint="/risk-assessments/{page.params.id}/action-plan"
			extraParams={planQuery.toString()}
			fieldComponents={{ risk_scenarios: ActionPlanScenariosCell }}
			columnSelector={true}
			columnStateKey="applied-controls:risk-action-plan"
			fields={[
				'ref_id',
				'name',
				'status',
				'progress_field',
				'priority',
				'category',
				'csf_function',
				'owner',
				'eta',
				'expiry_date',
				'control_impact',
				'effort',
				'annual_cost',
				'risk_scenarios'
			]}
		/>
	</div>
</div>
