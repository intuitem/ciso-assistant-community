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
	{#if data.business_impact_analysis.perimeter?.id || data.business_impact_analysis.folder?.id}
		<p class="font-semibold text-lg">
			{#if data.business_impact_analysis.perimeter?.id}
				{m.perimeter()}:
				<a
					class="unstyled text-primary-500 hover:text-primary-700 cursor-pointer"
					href="/perimeters/{data.business_impact_analysis.perimeter.id}/"
					>{data.business_impact_analysis.perimeter.str}</a
				>
			{:else}
				{m.folder()}:
				<a
					class="unstyled text-primary-500 hover:text-primary-700 cursor-pointer"
					href="/folders/{data.business_impact_analysis.folder.id}/"
					>{data.business_impact_analysis.folder.str}</a
				>
			{/if}
		</p>
		<p>/</p>
	{/if}
	<p class="font-semibold text-lg">
		{m.businessImpactAnalysis()}:
		<a
			class="unstyled text-primary-500 hover:text-primary-700 cursor-pointer"
			href="/business-impact-analysis/{data.business_impact_analysis.id}/"
			>{[data.business_impact_analysis.name, data.business_impact_analysis.version]
				.filter(Boolean)
				.join(' - ')}</a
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
				href={`/applied-controls/flash-mode?business_impact_analyses=${page.params.id}&backUrl=${encodeURIComponent(page.url.pathname)}&backLabel=${encodeURIComponent(m.actionPlan())}`}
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
			baseEndpoint="/applied-controls?business_impact_analyses={page.params.id}"
			columnStateKey="applied-controls:bia-action-plan"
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
