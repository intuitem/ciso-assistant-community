<script lang="ts">
	import type { PageData } from './$types';
	import { m } from '#paraglide/messages.js';
	import { goto } from '$app/navigation';
	import ModelTable from '#lib/components/ModelTable/ModelTable.svelte';
	import ActivityTracker from '#lib/components/DataViz/ActivityTracker.svelte';
	import LoadingSpinner from '#lib/components/utils/LoadingSpinner.svelte';
	import { listViewFields } from '#lib/utils/table.js';
	import Dropdown from '#lib/components/Dropdown/Dropdown.svelte';
	import AutocompleteSelect from '#lib/components/Forms/AutocompleteSelect.svelte';
	import { defaults } from 'sveltekit-superforms';
	import { superForm } from 'sveltekit-superforms/client';
	import { zod4 as zod } from 'sveltekit-superforms/adapters';
	import { z } from 'zod';

	let { data }: { data: PageData } = $props();

	const appliedControlFilters = listViewFields['applied-controls'].filters;
	const APPLIED_CONTROL_FILTERS = {
		status: appliedControlFilters.status,
		priority: appliedControlFilters.priority,
		folder: appliedControlFilters.folder
	};

	let showEmptySections = $state(false);
	// Journey approvals can be asked for with the validations feature off: only what is
	// still waiting is listed then.
	const waitingOnly = $derived(data.featureflags?.validation_flows ? '' : '&status=submitted');

	// Check if user can use the filter (global admin or domain manager)
	const canUseActorFilter = $derived(
		data.user.is_admin ||
			data.user.user_groups?.some(
				(g: { name: string }) => g.name === 'BI-UG-DMA' || g.name === 'BI-UG-ADM'
			)
	);

	// Filter mode state
	type FilterMode = 'current_user' | 'filter';
	let filterMode = $state<FilterMode>(data.filterActorIds?.length ? 'filter' : 'current_user');
	let selectedActorIds = $state<string[]>(data.filterActorIds || []);
	let selectedActorLabels = $state<string[]>(data.filterActorLabels || []);

	// Create a form for the AutocompleteSelect using proper superForm initialization
	const actorFilterSchema = z.object({
		actor: z.array(z.string()).nullable()
	});
	const actorFormObj = superForm(
		defaults({ actor: data.filterActorIds || [] }, zod(actorFilterSchema)),
		{
			SPA: true,
			validators: zod(actorFilterSchema),
			dataType: 'json'
		}
	);
	const { form: actorFormData } = actorFormObj;

	function buildMultiParam(key: string, values: string[]): string {
		if (!values || values.length === 0) return '';
		return values.map((v) => `${key}=${v}`).join('&');
	}

	let actorIds = $derived(data.actorIds || []);
	let approverUserIds = $derived(data.approverUserIds || []);
	let ownerParams = $derived(buildMultiParam('owner', actorIds));
	let ownersParams = $derived(buildMultiParam('owners', actorIds));
	let authorsParams = $derived(buildMultiParam('authors', actorIds));
	let assignedToParams = $derived(buildMultiParam('assigned_to', actorIds));
	let approverParams = $derived(buildMultiParam('approver', approverUserIds));
	let reviewersParams = $derived(buildMultiParam('reviewers', actorIds));

	function toggleTeamAssignments() {
		const params = new URLSearchParams();
		params.set('include_teams', (!data.includeTeams).toString());
		if (filterMode === 'filter' && selectedActorIds.length > 0) {
			selectedActorIds.forEach((id) => params.append('actor', id));
		}
		goto(`/my-assignments?${params.toString()}`, { refreshAll: true });
	}

	function applyFilter() {
		const params = new URLSearchParams();
		params.set('include_teams', data.includeTeams.toString());
		if (filterMode === 'filter' && selectedActorIds.length > 0) {
			selectedActorIds.forEach((id) => params.append('actor', id));
		}
		goto(`/my-assignments?${params.toString()}`, { refreshAll: true });
	}

	function handleFilterModeChange(mode: FilterMode) {
		filterMode = mode;
		if (mode === 'current_user') {
			selectedActorIds = [];
			selectedActorLabels = [];
			$actorFormData.actor = [];
			// Apply immediately when switching back to current user
			applyFilter();
		}
	}

	function handleActorChange(value: string[] | null) {
		selectedActorIds = value || [];
	}
</script>

<div class="flex items-center justify-between p-2 mb-2">
	<div class="flex flex-col gap-2">
		<h2 class="text-xl font-semibold">
			{m.myAssignments()}
			{#if filterMode === 'filter' && selectedActorLabels.length > 0}
				<span class="text-base font-normal text-surface-600-400">
					- {selectedActorLabels.join(', ')}
				</span>
			{/if}
		</h2>
	</div>
	<div class="flex gap-2">
		<button
			type="button"
			class="btn btn-sm preset-outlined-surface-500"
			onclick={toggleTeamAssignments}
		>
			<i class="fa-solid {data.includeTeams ? 'fa-user' : 'fa-users'} mr-2"></i>
			{data.includeTeams ? m.directAssignmentsOnly() : m.includeTeamAssignments()}
		</button>
		<button
			type="button"
			class="btn btn-sm preset-outlined-surface-500"
			onclick={() => (showEmptySections = !showEmptySections)}
		>
			<i class="fa-solid {showEmptySections ? 'fa-eye-slash' : 'fa-eye'} mr-2"></i>
			{showEmptySections ? m.hideEmptySections() : m.showEmptySections()}
		</button>
	</div>
</div>

{#if canUseActorFilter}
	<div class="px-2 mb-4">
		<Dropdown
			header={m.filterScope()}
			icon="fa-solid fa-filter"
			style="bg-surface-50-950"
			open={filterMode === 'filter'}
		>
			<div class="p-4 space-y-4">
				<div class="flex gap-4">
					<label class="flex items-center gap-2 cursor-pointer">
						<input
							type="radio"
							name="filter_mode"
							value="current_user"
							checked={filterMode === 'current_user'}
							onchange={() => handleFilterModeChange('current_user')}
							class="radio"
						/>
						<span>{m.currentUser()}</span>
					</label>
					<label class="flex items-center gap-2 cursor-pointer">
						<input
							type="radio"
							name="filter_mode"
							value="filter"
							checked={filterMode === 'filter'}
							onchange={() => handleFilterModeChange('filter')}
							class="radio"
						/>
						<span>{m.filterByActor()}</span>
					</label>
				</div>

				{#if filterMode === 'filter'}
					<div class="flex items-end gap-4">
						<div class="flex-1">
							<AutocompleteSelect
								form={actorFormObj}
								field="actor"
								multiple
								label={m.actor()}
								optionsEndpoint="actors"
								optionsLabelField="str"
								optionsInfoFields={{
									fields: [{ field: 'type', translate: true }],
									position: 'prefix'
								}}
								onChange={handleActorChange}
							/>
						</div>
						<button
							type="button"
							class="btn preset-filled-primary-500"
							onclick={applyFilter}
							disabled={selectedActorIds.length === 0}
						>
							<i class="fa-solid fa-check mr-2"></i>
							{m.apply()}
						</button>
					</div>
				{/if}
			</div>
		</Dropdown>
	</div>
{/if}

{#await data.stream.counts}
	<div class="flex items-center justify-center p-8">
		<LoadingSpinner />
	</div>
{:then counts}
	<div class="grid grid-cols-12 gap-4 p-2">
		{#if showEmptySections || counts.appliedControls > 0}
			<div
				class="col-span-7 bg-linear-to-br from-pink-200 to-pink-50 dark:from-pink-950/40 dark:to-pink-950/10 p-2 rounded"
			>
				<div class="font-bold mb-2">
					<i class="fa-solid fa-fire-extinguisher mr-2"></i>{m.appliedControls()}
					{#if counts.appliedControls > 0}
						<span class="badge preset-tonal-surface ml-2">{counts.appliedControls}</span>
					{/if}
				</div>
				<ModelTable
					source={{
						head: {
							ref_id: 'ref_id',
							name: 'name',
							status: 'status',
							priority: 'priority',
							eta: 'eta',
							folder: 'folder'
						},
						body: [],
						filters: APPLIED_CONTROL_FILTERS
					}}
					URLModel="applied-controls"
					fields={['ref_id', 'name', 'status', 'priority', 'eta', 'folder']}
					baseEndpoint="/applied-controls?{ownerParams}"
				/>
			</div>
			<div class="col-span-5 p-2 flex items-center justify-center">
				<ActivityTracker metrics={data.data.metrics} />
			</div>
		{/if}
		{#if showEmptySections || counts.tasks > 0}
			<div
				class="col-span-6 bg-linear-to-br from-violet-200 to-violet-50 dark:from-violet-950/40 dark:to-violet-950/10 p-2 rounded"
			>
				<div class="font-bold mb-2">
					<i class="fa-solid fa-note-sticky mr-2"></i>{m.tasks()}
					{#if counts.tasks > 0}
						<span class="badge preset-tonal-surface ml-2">{counts.tasks}</span>
					{/if}
				</div>
				<ModelTable
					source={{
						head: {
							name: 'name',
							status: 'status',
							is_recurrent: 'is_recurrent',
							next_occurrence: 'next_occurrence'
						},
						body: []
					}}
					hideFilters={true}
					URLModel="task-templates"
					fields={['name', 'status', 'is_recurrent', 'next_occurrence']}
					baseEndpoint="/task-templates?{assignedToParams}"
				/>
			</div>
		{/if}
		{#if showEmptySections || counts.complianceAssessments > 0}
			<div
				class="col-span-6 bg-linear-to-br from-blue-200 to-blue-50 dark:from-blue-950/40 dark:to-blue-950/10 p-2 rounded"
			>
				<div class="font-bold mb-2">
					<i class="fa-solid fa-certificate mr-2"></i>{m.complianceAssessments()}
					{#if counts.complianceAssessments > 0}
						<span class="badge preset-tonal-surface ml-2">{counts.complianceAssessments}</span>
					{/if}
				</div>
				<ModelTable
					source={{
						head: {
							name: 'name',
							status: 'status',
							eta: 'eta',
							progress: 'progress',
							perimeter: 'perimeter'
						},
						body: []
					}}
					hideFilters={true}
					URLModel="compliance-assessments"
					fields={['name', 'status', 'eta', 'progress', 'perimeter']}
					baseEndpoint="/compliance-assessments?{authorsParams}"
				/>
			</div>
		{/if}
		{#if showEmptySections || counts.riskAssessments > 0}
			<div
				class="col-span-6 bg-linear-to-br from-blue-200 to-blue-50 dark:from-blue-950/40 dark:to-blue-950/10 p-2 rounded"
			>
				<div class="font-bold mb-2">
					<i class="fa-solid fa-magnifying-glass-chart mr-2"></i>{m.riskAssessments()}
					{#if counts.riskAssessments > 0}
						<span class="badge preset-tonal-surface ml-2">{counts.riskAssessments}</span>
					{/if}
				</div>
				<ModelTable
					source={{
						head: {
							name: 'name',
							status: 'status',
							eta: 'eta',
							perimeter: 'perimeter'
						},
						body: []
					}}
					hideFilters={true}
					URLModel="risk-assessments"
					fields={['name', 'status', 'eta', 'perimeter']}
					baseEndpoint="/risk-assessments?{authorsParams}"
				/>
			</div>
		{/if}
		{#if showEmptySections || counts.riskScenarios > 0}
			<div
				class="col-span-6 bg-linear-to-br from-violet-200 to-violet-50 dark:from-violet-950/40 dark:to-violet-950/10 p-2 rounded"
			>
				<div class="font-bold mb-2">
					<i class="fa-solid fa-clone mr-2"></i>{m.riskScenarios()}
					{#if counts.riskScenarios > 0}
						<span class="badge preset-tonal-surface ml-2">{counts.riskScenarios}</span>
					{/if}
				</div>
				<ModelTable
					source={{
						head: {
							ref_id: 'ref_id',
							name: 'name',
							current_level: 'current_level',
							residual_level: 'residual_level',
							risk_assessment: 'risk_assessment'
						},
						body: []
					}}
					hideFilters={true}
					URLModel="risk-scenarios"
					fields={['ref_id', 'name', 'current_level', 'residual_level', 'risk_assessment']}
					baseEndpoint="/risk-scenarios?{ownerParams}"
				/>
			</div>
		{/if}
		{#if showEmptySections || counts.incidents > 0}
			<div
				class="col-span-6 bg-linear-to-br from-violet-200 to-violet-50 dark:from-violet-950/40 dark:to-violet-950/10 p-2 rounded"
			>
				<div class="font-bold mb-2">
					<i class="fa-solid fa-bug mr-2"></i>{m.incidents()}
					{#if counts.incidents > 0}
						<span class="badge preset-tonal-surface ml-2">{counts.incidents}</span>
					{/if}
				</div>
				<ModelTable
					source={{
						head: {
							ref_id: 'ref_id',
							name: 'name',
							status: 'status',
							severity: 'severity',
							folder: 'folder'
						},
						body: []
					}}
					hideFilters={true}
					URLModel="incidents"
					fields={['ref_id', 'name', 'status', 'severity', 'folder']}
					baseEndpoint="/incidents?{ownersParams}"
				/>
			</div>
		{/if}
		{#if showEmptySections || counts.securityExceptions > 0}
			<div
				class="col-span-6 bg-linear-to-br from-blue-200 to-blue-50 dark:from-blue-950/40 dark:to-blue-950/10 p-2 rounded"
			>
				<div class="font-bold mb-2">
					<i class="fa-solid fa-circle-exclamation mr-2"></i>{m.securityExceptions()}
					{#if counts.securityExceptions > 0}
						<span class="badge preset-tonal-surface ml-2">{counts.securityExceptions}</span>
					{/if}
				</div>
				<ModelTable
					source={{
						head: {
							name: 'name',
							status: 'status',
							severity: 'severity',
							expiration_date: 'expiration_date',
							folder: 'folder'
						},
						body: []
					}}
					hideFilters={true}
					URLModel="security-exceptions"
					fields={['name', 'status', 'severity', 'expiration_date', 'folder']}
					baseEndpoint="/security-exceptions?{ownersParams}"
				/>
			</div>
		{/if}
		{#if showEmptySections || counts.findingsAssessments > 0}
			<div
				class="col-span-6 bg-linear-to-br from-blue-200 to-blue-50 dark:from-blue-950/40 dark:to-blue-950/10 p-2 rounded"
			>
				<div class="font-bold mb-2">
					<i class="fa-solid fa-clipboard-list mr-2"></i>{m.findingsAssessments()}
					{#if counts.findingsAssessments > 0}
						<span class="badge preset-tonal-surface ml-2">{counts.findingsAssessments}</span>
					{/if}
				</div>
				<ModelTable
					source={{
						head: {
							name: 'name',
							status: 'status',
							category: 'category',
							perimeter: 'perimeter'
						},
						body: []
					}}
					hideFilters={true}
					URLModel="findings-assessments"
					fields={['name', 'status', 'category', 'perimeter']}
					baseEndpoint="/findings-assessments?{authorsParams}"
				/>
			</div>
		{/if}
		{#if approverParams && ((showEmptySections && data.featureflags?.validation_flows) || counts.validationFlows > 0)}
			<div
				class="col-span-6 bg-linear-to-br from-orange-200 to-orange-50 dark:from-orange-950/40 dark:to-orange-950/10 p-2 rounded"
			>
				<div class="font-bold mb-2">
					<i class="fa-solid fa-check-circle mr-2"></i>{m.validationFlows()}
					{#if counts.validationFlows > 0}
						<span class="badge preset-tonal-surface ml-2">{counts.validationFlows}</span>
					{/if}
				</div>
				<ModelTable
					source={{
						head: {
							ref_id: 'ref_id',
							status: 'status',
							created_at: 'created_at',
							requester: 'requester',
							folder: 'folder'
						},
						body: []
					}}
					hideFilters={true}
					URLModel="validation-flows"
					fields={['ref_id', 'status', 'created_at', 'requester', 'folder']}
					baseEndpoint="/validation-flows?{approverParams}{waitingOnly}"
				/>
			</div>
		{/if}
		{#if approverParams && (showEmptySections || counts.riskAcceptances > 0)}
			<div
				class="col-span-6 bg-linear-to-br from-yellow-200 to-yellow-50 dark:from-yellow-950/40 dark:to-yellow-950/10 p-2 rounded"
			>
				<div class="font-bold mb-2">
					<i class="fa-solid fa-signature mr-2"></i>{m.riskAcceptances()}
					{#if counts.riskAcceptances > 0}
						<span class="badge preset-tonal-surface ml-2">{counts.riskAcceptances}</span>
					{/if}
				</div>
				<ModelTable
					source={{
						head: {
							name: 'name',
							expiry_date: 'expiry_date',
							folder: 'folder'
						},
						body: []
					}}
					hideFilters={true}
					URLModel="risk-acceptances"
					fields={['name', 'expiry_date', 'folder']}
					baseEndpoint="/risk-acceptances?{approverParams}&state=submitted"
				/>
			</div>
		{/if}
		{#if data.quickFormsEnabled && (showEmptySections || counts.quickFormResponses > 0)}
			<div
				class="col-span-6 bg-linear-to-br from-sky-200 to-sky-50 dark:from-sky-950/40 dark:to-sky-950/10 p-2 rounded"
			>
				<div class="font-bold mb-2">
					<i class="fa-solid fa-clipboard-question mr-2"></i>{m.quickFormResponses()}
					{#if counts.quickFormResponses > 0}
						<span class="badge preset-tonal-surface ml-2">{counts.quickFormResponses}</span>
					{/if}
				</div>
				<ModelTable
					source={{
						head: {
							ref_id: 'ref_id',
							name: 'name',
							quick_form: 'quickForm',
							status: 'status',
							respondents: 'respondents',
							assignee: 'assignee',
							due_date: 'dueDate',
							folder: 'domain'
						},
						body: []
					}}
					hideFilters={true}
					URLModel="quick-form-responses"
					fields={[
						'ref_id',
						'name',
						'quick_form',
						'status',
						'respondents',
						'assignee',
						'due_date',
						'folder'
					]}
					baseEndpoint="/quick-form-responses?{reviewersParams}&status=submitted&status=in_review"
				/>
			</div>
		{/if}
		{#if showEmptySections || counts.findings > 0}
			<div
				class="col-span-6 bg-linear-to-br from-violet-200 to-violet-50 dark:from-violet-950/40 dark:to-violet-950/10 p-2 rounded"
			>
				<div class="font-bold mb-2">
					<i class="fa-solid fa-triangle-exclamation mr-2"></i>{m.findings()}
					{#if counts.findings > 0}
						<span class="badge preset-tonal-surface ml-2">{counts.findings}</span>
					{/if}
				</div>
				<ModelTable
					source={{
						head: {
							ref_id: 'ref_id',
							name: 'name',
							severity: 'severity',
							status: 'status'
						},
						body: []
					}}
					hideFilters={true}
					URLModel="findings"
					fields={['ref_id', 'name', 'severity', 'status']}
					baseEndpoint="/findings?{ownerParams}"
				/>
			</div>
		{/if}
		{#if showEmptySections || counts.organisationObjectives > 0}
			<div
				class="col-span-6 bg-linear-to-br from-green-200 to-green-50 dark:from-green-950/40 dark:to-green-950/10 p-2 rounded"
			>
				<div class="font-bold mb-2">
					<i class="fa-solid fa-bullseye mr-2"></i>{m.organisationObjectives()}
					{#if counts.organisationObjectives > 0}
						<span class="badge preset-tonal-surface ml-2">{counts.organisationObjectives}</span>
					{/if}
				</div>
				<ModelTable
					source={{
						head: {
							ref_id: 'ref_id',
							name: 'name',
							status: 'status',
							health: 'health',
							folder: 'folder'
						},
						body: []
					}}
					hideFilters={true}
					URLModel="organisation-objectives"
					fields={['ref_id', 'name', 'status', 'health', 'folder']}
					baseEndpoint="/organisation-objectives?{assignedToParams}"
				/>
			</div>
		{/if}
		{#if showEmptySections || counts.rightRequests > 0}
			<div
				class="col-span-6 bg-linear-to-br from-orange-200 to-orange-50 dark:from-orange-950/40 dark:to-orange-950/10 p-2 rounded"
			>
				<div class="font-bold mb-2">
					<i class="fa-solid fa-user-shield mr-2"></i>{m.rightRequests()}
					{#if counts.rightRequests > 0}
						<span class="badge preset-tonal-surface ml-2">{counts.rightRequests}</span>
					{/if}
				</div>
				<ModelTable
					source={{
						head: {
							ref_id: 'ref_id',
							name: 'name',
							request_type: 'request_type',
							status: 'status',
							due_date: 'due_date'
						},
						body: []
					}}
					hideFilters={true}
					URLModel="right-requests"
					fields={['ref_id', 'name', 'request_type', 'status', 'due_date']}
					baseEndpoint="/right-requests?{ownerParams}"
				/>
			</div>
		{/if}
		{#if showEmptySections || counts.metricInstances > 0}
			<div
				class="col-span-6 bg-linear-to-br from-teal-200 to-teal-50 dark:from-teal-950/40 dark:to-teal-950/10 p-2 rounded"
			>
				<div class="font-bold mb-2">
					<i class="fa-solid fa-chart-line mr-2"></i>{m.metricInstances()}
					{#if counts.metricInstances > 0}
						<span class="badge preset-tonal-surface ml-2">{counts.metricInstances}</span>
					{/if}
				</div>
				<ModelTable
					source={{
						head: {
							ref_id: 'ref_id',
							name: 'name',
							status: 'status',
							current_value: 'current_value',
							folder: 'folder'
						},
						body: []
					}}
					hideFilters={true}
					URLModel="metric-instances"
					fields={['ref_id', 'name', 'status', 'current_value', 'folder']}
					baseEndpoint="/metric-instances?{ownerParams}"
				/>
			</div>
		{/if}
	</div>
{/await}
