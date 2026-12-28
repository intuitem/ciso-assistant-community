<script lang="ts">
	import { getModalStore, type ModalStore } from './stores';
	import { m } from '#paraglide/messages.js';

	const modalStore: ModalStore = getModalStore();

	const cBase = 'card bg-surface-100-900 border border-surface-500 p-4 w-modal shadow-xl space-y-4';
	const cHeader = 'text-2xl font-bold';

	interface Domain {
		id: string;
		str: string;
		path: string[];
		groups: number;
	}

	interface Props {
		/** Exposes parent props to this component. */
		parent: any;
		domains: Domain[];
	}

	let { parent, domains }: Props = $props();

	// A domain's groups go together, so the choice is made per domain. Everything
	// the preview found is ticked to start with.
	// svelte-ignore state_referenced_locally
	let selected = $state(new Set(domains.map((domain) => domain.id)));
	const groups = $derived(
		domains.reduce((sum, domain) => sum + (selected.has(domain.id) ? domain.groups : 0), 0)
	);
	const allSelected = $derived(selected.size === domains.length);

	function toggle(id: string) {
		const next = new Set(selected);
		if (!next.delete(id)) next.add(id);
		selected = next;
	}

	function toggleAll() {
		selected = allSelected ? new Set() : new Set(domains.map((domain) => domain.id));
	}

	// Answers with the ids of the ticked domains: the caller cleans these only.
	function confirm() {
		$modalStore[0]?.response?.([...selected]);
		modalStore.close();
	}
</script>

{#if $modalStore[0]}
	<div class="modal-example-form {cBase}" data-testid="clean-iam-groups-modal">
		<header class={cHeader}>{m.iamGroupsCleanUnused()}</header>
		<article class="space-y-3">
			<p>{m.iamGroupsCleanUnusedPreview({ groups, domains: selected.size })}</p>
			<p class="text-sm text-surface-600-400">{m.iamGroupsCleanUnusedKept()}</p>
			<label class="flex items-center gap-2 text-sm font-semibold">
				<input
					type="checkbox"
					class="checkbox"
					checked={allSelected}
					indeterminate={selected.size > 0 && !allSelected}
					data-testid="clean-iam-groups-select-all"
					onchange={toggleAll}
				/>
				{m.selectAll()}
			</label>
			<ul
				class="max-h-80 overflow-y-auto border border-surface-300-700 rounded-container divide-y divide-surface-200-800"
			>
				{#each domains as domain (domain.id)}
					<li>
						<label class="flex items-baseline gap-2 px-3 py-1 text-sm cursor-pointer">
							<input
								type="checkbox"
								class="checkbox self-center"
								checked={selected.has(domain.id)}
								onchange={() => toggle(domain.id)}
							/>
							<span class="break-all grow">{domain.path.join(' / ')}</span>
							<span class="shrink-0 text-surface-600-400">
								{m.iamGroupsCleanUnusedGroupCount({ count: domain.groups })}
							</span>
						</label>
					</li>
				{/each}
			</ul>
		</article>
		<footer class="modal-footer {parent.regionFooter} flex justify-end space-x-2">
			<button type="button" class="btn preset-outlined" onclick={parent.onClose}>
				{m.cancel()}
			</button>
			<button
				class="btn preset-filled-error-500"
				type="button"
				data-testid="clean-iam-groups-confirm"
				disabled={selected.size === 0}
				onclick={confirm}
			>
				{m.iamGroupsCleanUnusedConfirm()}
			</button>
		</footer>
	</div>
{/if}
