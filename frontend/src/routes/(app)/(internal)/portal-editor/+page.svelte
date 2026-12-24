<script lang="ts">
	import { enhance } from '$app/forms';
	import { m } from '#paraglide/messages.js';
	import { getModalStore } from '#lib/components/Modals/stores.js';
	import Overlay from '#lib/components/PortalEditor/Overlay.svelte';
	import Panel from '#lib/components/PortalEditor/Panel.svelte';
	import { GHOST, GHOST_DELETE, NEUTRAL } from '#lib/components/PortalEditor/styles.js';
	import { confirmDeleteForm } from '#lib/utils/portalActions.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	const modalStore = getModalStore();
	const confirmDelete = (e: MouseEvent, name: string) => confirmDeleteForm(modalStore, e, name);

	const internalPortals = $derived((data.portals ?? []).filter((p: any) => !p.is_public));
	const publicPortals = $derived((data.portals ?? []).filter((p: any) => p.is_public));

	let creating = $state<null | 'internal' | 'public'>(null);
	let newName = $state('');

	function openCreate(type: 'internal' | 'public') {
		newName = '';
		creating = type;
	}
</script>

{#snippet portalRow(p: any)}
	<div class="flex flex-wrap items-center justify-between gap-2 px-6 py-3 hover:bg-primary-500/5">
		<div class="flex items-center gap-3">
			<i class="fa-solid fa-window-maximize text-primary-600-400"></i>
			<a href="/portal-editor/{p.id}" class="font-semibold hover:text-primary-700-300">{p.name}</a>
			{#if p.status === 'published'}
				<a
					href={p.is_public ? `/trust/${p.public_token}` : `/portal/${p.id}`}
					target={p.is_public ? '_blank' : undefined}
					rel={p.is_public ? 'noopener' : undefined}
					class={GHOST}
					aria-label={m.open()}><i class="fa-solid fa-arrow-up-right-from-square"></i></a
				>
			{/if}
			<span
				class="text-xs rounded-full px-2 py-0.5 {p.status === 'published'
					? 'bg-success-500/15 text-success-800 dark:text-success-300'
					: 'bg-surface-200-800 text-surface-700-300'}">{safeTranslate(p.status)}</span
			>
			{#if p.is_default}<span class="text-xs text-surface-600-400">{m.default()}</span>{/if}
		</div>
		<div class="flex items-center gap-2">
			<a href="/portal-editor/{p.id}" class="btn btn-sm {NEUTRAL}">{m.edit()}</a>
			<form
				method="POST"
				action="?/deletePortal"
				use:enhance={() =>
					({ update }) =>
						update({ navigate: false })}
			>
				<input type="hidden" name="id" value={p.id} />
				<button
					type="button"
					onclick={(e) => confirmDelete(e, p.name)}
					class={GHOST_DELETE}
					aria-label={m.delete()}
					title={m.delete()}
				>
					<i class="fa-solid fa-trash"></i>
				</button>
			</form>
		</div>
	</div>
{/snippet}

{#snippet internalActions()}
	<button onclick={() => openCreate('internal')} class="btn btn-sm preset-filled-primary-500">
		<i class="fa-solid fa-plus mr-1"></i>{m.add()}
	</button>
{/snippet}

{#snippet publicActions()}
	<a href="/portal-editor/snapshots" class="btn btn-sm {NEUTRAL}">
		<i class="fa-solid fa-chart-pie mr-1"></i>{m.frameworkSnapshots()}
	</a>
	<a href="/portal-editor/documents" class="btn btn-sm {NEUTRAL}">
		<i class="fa-solid fa-folder-open mr-1"></i>{m.publicDocuments()}
	</a>
	{#if data.pendingRequests !== null}
		<a href="/portal-editor/requests" class="btn btn-sm {NEUTRAL}">
			<i class="fa-solid fa-inbox mr-1"></i>{m.accessRequests()}
			{#if data.pendingRequests}
				<span class="rounded-full bg-primary-500 px-2 text-xs text-white" title={m.pending()}
					>{data.pendingRequests}</span
				>
			{/if}
		</a>
	{/if}
	<button onclick={() => openCreate('public')} class="btn btn-sm preset-filled-primary-500">
		<i class="fa-solid fa-plus mr-1"></i>{m.add()}
	</button>
{/snippet}

<div class="space-y-6">
	<Panel title={m.internalPortals()} count={internalPortals.length} actions={internalActions}>
		<div class="divide-y divide-surface-200-800">
			{#each internalPortals as p}
				{@render portalRow(p)}
			{:else}
				<p class="px-6 py-4 text-sm text-surface-600-400">{m.noInternalPortals()}</p>
			{/each}
		</div>
	</Panel>

	<Panel title={m.publicPortals()} count={publicPortals.length} actions={publicActions}>
		<p class="border-b border-surface-200-800 px-6 py-3 text-sm text-surface-600-400">
			{m.publicPortalsHelp()}
		</p>
		<div class="divide-y divide-surface-200-800">
			{#each publicPortals as p}
				{@render portalRow(p)}
			{:else}
				<p class="px-6 py-4 text-sm text-surface-600-400">{m.noPublicPortals()}</p>
			{/each}
		</div>
	</Panel>
</div>

{#if creating}
	<Overlay onclose={() => (creating = null)}>
		<h2 class="text-lg font-bold">
			{creating === 'public' ? m.newPublicPortal() : m.newInternalPortal()}
		</h2>
		<form
			method="POST"
			action="?/createPortal"
			use:enhance={() =>
				({ update }) =>
					update({ navigate: false })}
			class="space-y-3"
		>
			<input type="hidden" name="visibility" value={creating} />
			<label class="block text-sm">
				<span class="block text-surface-600-400">{m.name()}</span>
				<input name="name" bind:value={newName} required class="input w-full rounded-md" />
			</label>
			<div class="flex justify-end gap-2">
				<button type="button" onclick={() => (creating = null)} class="btn btn-sm {NEUTRAL}"
					>{m.cancel()}</button
				>
				<button class="btn btn-sm preset-filled-primary-500">{m.create()}</button>
			</div>
		</form>
	</Overlay>
{/if}
