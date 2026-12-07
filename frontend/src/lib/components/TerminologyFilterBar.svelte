<script lang="ts">
	import type { TerminologyFilters } from '#lib/utils/terminology-filters.js';
	import { m } from '#paraglide/messages.js';
	import { Popover } from '@skeletonlabs/skeleton-svelte';

	interface Props {
		filters: TerminologyFilters;
	}

	let { filters = $bindable() }: Props = $props();

	let open = $state(false);
	let filterCount = $derived(
		(filters.origin !== 'all' ? 1 : 0) + (filters.visibility !== 'all' ? 1 : 0)
	);

	function resetFilters() {
		filters.origin = 'all';
		filters.visibility = 'all';
		open = false;
	}
</script>

<!-- Mirrors the ModelTable toolbar: filter popover, then search. -->
<div class="flex items-center gap-2" data-testid="terminology-filters">
	<Popover
		{open}
		onOpenChange={(e) => (open = e.open)}
		positioning={{ placement: 'bottom-start' }}
		autoFocus={false}
	>
		<Popover.Trigger class="btn preset-filled-primary-500 h-9 inline-flex items-center">
			<i class="fa-solid fa-filter mr-2"></i>
			{m.filters()}
			{#if filterCount}
				<span class="text-sm">{filterCount}</span>
			{/if}
		</Popover.Trigger>
		<Popover.Positioner class="z-50!">
			<Popover.Content
				class="card p-2 bg-surface-50-950 max-w-lg shadow-lg space-y-2 border border-surface-200-800"
			>
				<label class="label">
					<span class="text-sm font-semibold">{m.builtin()}</span>
					<select class="select" bind:value={filters.origin}>
						<option value="all">{m.terminologyOriginAll()}</option>
						<option value="builtin">{m.terminologyOriginBuiltin()}</option>
						<option value="custom">{m.terminologyOriginCustom()}</option>
					</select>
				</label>
				<label class="label">
					<span class="text-sm font-semibold">{m.visible()}</span>
					<select class="select" bind:value={filters.visibility}>
						<option value="all">{m.terminologyVisibilityAll()}</option>
						<option value="visible">{m.terminologyVisibilityVisible()}</option>
						<option value="hidden">{m.terminologyVisibilityHidden()}</option>
					</select>
				</label>
				{#if filterCount > 0}
					<div class="flex justify-end pt-1">
						<button type="button" class="btn preset-tonal-surface text-sm" onclick={resetFilters}>
							<i class="fa-solid fa-rotate-left mr-2"></i>
							{m.resetFilters()}
						</button>
					</div>
				{/if}
			</Popover.Content>
		</Popover.Positioner>
	</Popover>
	<input
		class="input bg-surface-50-950 max-w-2xl"
		placeholder={m.searchPlaceholder()}
		data-testid="search-input"
		type="search"
		bind:value={filters.query}
	/>
</div>
