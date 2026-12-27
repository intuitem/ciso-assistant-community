<script lang="ts">
	import { getModalStore, type ModalStore } from './stores';
	import { m } from '#paraglide/messages.js';

	const modalStore: ModalStore = getModalStore();

	const cBase = 'card bg-surface-100-900 border border-surface-500 p-4 w-modal shadow-xl space-y-4';
	const cHeader = 'text-2xl font-bold';

	// More rows than this are not worth reading one by one: the rest is counted.
	const SHOWN = 200;

	interface Domain {
		id: string;
		str: string;
		path: string[];
		groups: number;
	}

	interface Props {
		/** Exposes parent props to this component. */
		parent: any;
		groups: number;
		domains: Domain[];
	}

	let { parent, groups, domains }: Props = $props();
</script>

{#if $modalStore[0]}
	<div class="modal-example-form {cBase}" data-testid="clean-iam-groups-modal">
		<header class={cHeader}>{m.iamGroupsCleanUnused()}</header>
		<article class="space-y-3">
			<p>{m.iamGroupsCleanUnusedPreview({ groups, domains: domains.length })}</p>
			<p class="text-sm text-surface-600-400">{m.iamGroupsCleanUnusedKept()}</p>
			<ul
				class="max-h-80 overflow-y-auto border border-surface-300-700 rounded-container divide-y divide-surface-200-800"
			>
				{#each domains.slice(0, SHOWN) as domain (domain.id)}
					<li class="flex items-baseline justify-between gap-4 px-3 py-1 text-sm">
						<span class="break-all">{domain.path.join(' / ')}</span>
						<span class="shrink-0 text-surface-600-400">
							{m.iamGroupsCleanUnusedGroupCount({ count: domain.groups })}
						</span>
					</li>
				{/each}
			</ul>
			{#if domains.length > SHOWN}
				<p class="text-sm text-surface-600-400">
					{m.iamGroupsCleanUnusedMore({ count: domains.length - SHOWN })}
				</p>
			{/if}
		</article>
		<footer class="modal-footer {parent.regionFooter} flex justify-end space-x-2">
			<button type="button" class="btn preset-outlined" onclick={parent.onClose}>
				{m.cancel()}
			</button>
			<button
				class="btn preset-filled-error-500"
				type="button"
				data-testid="clean-iam-groups-confirm"
				onclick={parent.onConfirm}
			>
				{m.iamGroupsCleanUnusedConfirm()}
			</button>
		</footer>
	</div>
{/if}
