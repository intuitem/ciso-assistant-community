<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import { setContext, type ComponentProps } from 'svelte';
	import GateDefaultApprovers from '#lib/components/ValidationFlows/GateDefaultApprovers.svelte';
	import { getModalStore, type ModalStore } from './stores';

	interface Props {
		parent: any;
		endpoint: string;
		presetName: string;
		/** What GET on the endpoint answers. */
		gates: ComponentProps<typeof GateDefaultApprovers>['gate'][];
	}

	let { parent, endpoint, presetName, gates }: Props = $props();

	const modalStore: ModalStore = getModalStore();
	// Someone who lost the right to approve must not vanish on the next save.
	setContext('formKeepsHiddenLinks', true);
</script>

{#if $modalStore[0]}
	<div
		class="card bg-surface-50-950 p-6 w-full max-w-3xl max-h-[90vh] overflow-y-auto shadow-xl space-y-5"
		data-testid="default-approvers-modal"
	>
		<header class="flex justify-between items-start gap-4">
			<div>
				<h2 class="text-xl font-bold">{m.defaultApprovers()}</h2>
				<p class="text-sm text-surface-600-400">{presetName}</p>
			</div>
			<button
				type="button"
				class="text-surface-500 hover:text-surface-700"
				onclick={parent.onClose}
				aria-label={m.close()}
			>
				<i class="fa-solid fa-times text-xl"></i>
			</button>
		</header>
		<p class="text-sm">{m.defaultApproversHelp()}</p>
		{#each gates as gate (gate.key)}
			<GateDefaultApprovers {endpoint} {gate} />
		{/each}
	</div>
{/if}
