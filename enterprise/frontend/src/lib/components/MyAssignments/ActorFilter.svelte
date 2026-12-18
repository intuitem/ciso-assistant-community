<script lang="ts">
	import { goto } from '$app/navigation';
	import { m } from '#paraglide/messages.js';
	import Dropdown from '#lib/components/Dropdown/Dropdown.svelte';
	import AutocompleteSelect from '#lib/components/Forms/AutocompleteSelect.svelte';
	import type { User } from '#lib/utils/types.js';
	import { defaults } from 'sveltekit-superforms';
	import { superForm } from 'sveltekit-superforms/client';
	import { zod4 as zod } from 'sveltekit-superforms/adapters';
	import { z } from 'zod';

	interface Props {
		data: { user: User | null; includeTeams: boolean; filterActorIds: string[] };
	}

	let { data }: Props = $props();

	// Check if user can use the filter (global admin or domain manager)
	const canUseActorFilter = $derived(
		data.user?.is_admin ||
			data.user?.user_groups?.some((g) => g.name === 'BI-UG-DMA' || g.name === 'BI-UG-ADM')
	);

	// Filter mode state
	type FilterMode = 'current_user' | 'filter';
	let filterMode = $state<FilterMode>(data.filterActorIds.length ? 'filter' : 'current_user');
	let selectedActorIds = $state<string[]>(data.filterActorIds);

	// Create a form for the AutocompleteSelect using proper superForm initialization
	const actorFilterSchema = z.object({
		actor: z.array(z.string()).nullable()
	});
	const actorFormObj = superForm(defaults({ actor: data.filterActorIds }, zod(actorFilterSchema)), {
		SPA: true,
		validators: zod(actorFilterSchema),
		dataType: 'json'
	});
	const { form: actorFormData } = actorFormObj;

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
			$actorFormData.actor = [];
			// Apply immediately when switching back to current user
			applyFilter();
		}
	}

	function handleActorChange(value: string[] | null) {
		selectedActorIds = value || [];
	}
</script>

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
