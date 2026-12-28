<script lang="ts">
	import { onMount } from 'svelte';
	import { m } from '#paraglide/messages.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { getModalStore, type ModalStore } from '#lib/components/Modals/stores.js';

	interface Props {
		parent: any;
		/** One line per staged change — moves and deletions — formatted for reading. */
		changes: string[];
		movedIds: string[];
		/** true when the draft removes domains as well as moving them */
		destructive?: boolean;
		onConfirm: () => void;
	}

	let { parent, changes, movedIds, destructive = false, onConfirm }: Props = $props();

	const modalStore: ModalStore = getModalStore();

	// Same contract as PromptConfirmModal: type the localized word for "yes".
	const yes = m.yes().toLowerCase();
	let userInput = $state('');
	const canConfirm = $derived(userInput.trim().toLowerCase() === yes);

	type Carried = {
		count: number;
		capped: boolean;
		groups: { label: string; count: number; capped: boolean }[];
	};
	let carried = $state<Carried | null>(null);
	let fetchError = $state(false);

	onMount(async () => {
		if (movedIds.length === 0) return;
		try {
			const res = await fetch('/fe-api/folders/move-preview', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ ids: movedIds })
			});
			if (!res.ok) throw new Error(`HTTP ${res.status}`);
			carried = (await res.json()).carried;
		} catch (e) {
			fetchError = true;
			console.error('Failed to fetch the move preview', e);
		}
	});

	function confirm() {
		if (!canConfirm) return;
		modalStore.close();
		onConfirm();
	}
</script>

<div
	class="card w-fit max-w-4xl space-y-4 border border-surface-500 bg-surface-100-900 p-4 shadow-xl"
>
	<header class="text-2xl font-bold">{m.domainBoardApplyTitle({ count: changes.length })}</header>

	<div class="max-h-64 overflow-y-auto rounded border border-surface-300-700 bg-surface-50-950 p-3">
		<ul class="space-y-1 font-mono text-xs text-surface-700-300">
			{#each changes as change}
				<li>{change}</li>
			{/each}
		</ul>
	</div>

	{#if movedIds.length > 0}
		{#if fetchError}
			<p class="text-sm text-error-600-400">{m.errorFetching()}</p>
		{:else if !carried}
			<p class="text-sm text-surface-600-400">{m.loading()}</p>
		{:else if carried.count > 0}
			<div class="text-sm" data-testid="domain-board-carried">
				<p class="mb-1 font-medium">
					{m.domainBoardCarried({ count: `${carried.count}${carried.capped ? '+' : ''}` })}
				</p>
				<ul class="max-h-40 overflow-y-auto text-surface-700-300">
					{#each carried.groups as group (group.label)}
						<li class="flex justify-between gap-4">
							<span>{safeTranslate(group.label)}</span>
							<span>{group.count}{group.capped ? '+' : ''}</span>
						</li>
					{/each}
				</ul>
			</div>
		{/if}

		<p
			class="rounded border border-warning-200-800 bg-warning-50-950 px-3 py-2 text-sm text-warning-700-300"
		>
			<i class="fa-solid fa-triangle-exclamation mr-1"></i>{m.domainBoardAccessWarning()}
		</p>
	{/if}

	{#if destructive}
		<p
			class="rounded border border-error-200-800 bg-error-50-950 px-3 py-2 text-sm text-error-700-300"
		>
			<i class="fa-solid fa-trash mr-1"></i>{m.domainBoardDeleteWarning()}
		</p>
	{/if}

	<form
		class="flex flex-col space-y-3"
		onsubmit={(e) => {
			e.preventDefault();
			confirm();
		}}
	>
		<p class="text-sm font-medium text-error-600-400">{m.confirmYes({ word: m.yes() })}</p>
		<input
			class="input"
			type="text"
			bind:value={userInput}
			placeholder={m.confirmYesPlaceHolder({ word: m.yes() })}
			aria-label={m.confirmYes({ word: m.yes() })}
		/>
		<div class="flex justify-end gap-2">
			<button type="button" class="btn preset-tonal-surface" onclick={parent.onClose}>
				{m.cancel()}
			</button>
			<button
				type="submit"
				class="btn {destructive ? 'preset-filled-error-500' : 'preset-filled-warning-500'}"
				disabled={!canConfirm}
			>
				{m.apply()}
			</button>
		</div>
	</form>
</div>
