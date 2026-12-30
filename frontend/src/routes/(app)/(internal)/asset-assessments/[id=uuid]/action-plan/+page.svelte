<script lang="ts">
	import { page } from '$app/state';
	import ModelTable from '#lib/components/ModelTable/ModelTable.svelte';
	import type { TableSource } from '#lib/components/ModelTable/types.js';
	import { tableSourceMapper } from '#lib/utils/table.js';
	import { m } from '#paraglide/messages.js';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	let { data } = $props();

	const appliedControlsHead = {
		name: 'name',
		status: 'status',
		priority: 'priority',
		category: 'category',
		csf_function: 'csfFunction',
		eta: 'eta',
		expiry_date: 'expiryDate',
		effort: 'effort',
		created_at: 'createdAt',
		updated_at: 'updatedAt'
	};
	const appliedControlsColumns = [
		'name',
		'status',
		'priority',
		'category',
		'csf_function',
		'eta',
		'expiry_date',
		'effort'
	];

	const appliedControls: TableSource = {
		head: appliedControlsHead,
		body: tableSourceMapper([], appliedControlsColumns),
		meta: []
	};
</script>

<div class="bg-surface-50-950 p-2 shadow-sm rounded-lg space-x-2 flex flex-row justify-center mb-2">
	<!-- The backend sends {} for a related object the user cannot view. -->
	{#if data.asset_assessment.bia?.id}
		<p class="font-semibold text-lg">
			{m.businessImpactAnalysis()}:
			<a
				class="unstyled text-primary-500 hover:text-primary-700 cursor-pointer"
				href="/business-impact-analysis/{data.asset_assessment.bia.id}/"
				>{data.asset_assessment.bia.name}</a
			>
		</p>
		<p>/</p>
	{/if}
	<p class="font-semibold text-lg">
		{m.assetAssessment()}:
		<a
			class="unstyled text-primary-500 hover:text-primary-700 cursor-pointer"
			href="/asset-assessments/{data.asset_assessment.id}/">{data.asset_assessment.str}</a
		>
	</p>
</div>
<div class="flex flex-col space-y-4 bg-surface-50-950 p-4 shadow-sm rounded-lg space-x-2">
	<div class="flex justify-between items-center w-full">
		<div class="flex-1">
			<p class="text-xl font-extrabold">{m.associatedAppliedControls()}</p>
		</div>
		<div class="flex gap-2 ml-auto">
			<Anchor
				breadcrumbAction="push"
				href={`/applied-controls/flash-mode?asset_assessments=${page.params.id}&backUrl=${encodeURIComponent(page.url.pathname)}&backLabel=${encodeURIComponent(m.actionPlan())}`}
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
			tags={false}
			baseEndpoint="/applied-controls?asset_assessments={page.params.id}"
			columnStateKey="applied-controls:asset-action-plan"
			fields={[
				'name',
				'status',
				'priority',
				'category',
				'csf_function',
				'eta',
				'expiry_date',
				'effort'
			]}
		/>
	</div>
</div>
