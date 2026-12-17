<script lang="ts">
	import type { Snippet } from 'svelte';
	import DocumentsOnRequestSettings from './DocumentsOnRequestSettings.svelte';
	import Panel from './Panel.svelte';
	import { enhance } from '$app/forms';
	import { page } from '$app/state';
	import { m } from '#paraglide/messages.js';
	import { confirmModal, getModalStore } from '#lib/components/Modals/stores.js';
	import AutocompleteSelect from '#lib/components/Forms/AutocompleteSelect.svelte';
	import { failedToast, savedToastEnhance } from '#lib/utils/portalActions.js';
	import { DEFAULT_ACCENT_HEX } from '#lib/utils/trustPortal.js';

	let {
		superform,
		portal,
		origin,
		published,
		toast
	}: { superform: any; portal: any; origin: string; published: boolean; toast: any } = $props();

	const modalStore = getModalStore();
	const { form: settingsData } = superform;
	const regenEnhance = savedToastEnhance(toast);

	const publicUrl = $derived(`${origin}/trust/${portal.public_token}`);

	async function copyLink() {
		try {
			await navigator.clipboard.writeText(publicUrl);
			toast.trigger({ message: m.selectionLinkCopied() });
		} catch {
			failedToast(toast, undefined);
		}
	}

	async function regenerate(e: MouseEvent) {
		const form = (e.currentTarget as HTMLElement).closest('form');
		if (await confirmModal(modalStore, m.regenerateLinkConfirm(), m.regenerateLink()))
			form?.requestSubmit();
	}
</script>

{#snippet panel(title: string, body: Snippet)}
	<Panel {title}><div class="space-y-5 p-6">{@render body()}</div></Panel>
{/snippet}

{#snippet insideApp()}
	{#if portal.is_public}
		<p class="text-xs text-surface-600-400">{m.portalInsideAppHelp()}</p>
	{/if}
	<label class="flex items-center gap-2 text-sm">
		<input type="checkbox" bind:checked={$settingsData.is_default} class="checkbox" />
		{m.defaultPortal()}
	</label>
	<label class="block text-sm">
		<span class="block text-surface-600-400">{m.order()}</span>
		<input type="number" bind:value={$settingsData.order} class="input rounded-md w-24" />
	</label>
	<AutocompleteSelect
		form={superform}
		multiple
		optionsEndpoint="user-groups"
		lazy
		field="audience_groups"
		pathField="path"
		label={m.audience()}
	/>
	<p class="text-xs text-surface-600-400">{m.audienceHelp()}</p>
{/snippet}

{#snippet publicPage()}
	<div class="grid gap-4 sm:grid-cols-2">
		<label class="block text-sm">
			<span class="block text-surface-600-400">{m.tagline()}</span>
			<input bind:value={$settingsData.branding.tagline} class="input rounded-md" />
		</label>
		<label class="block text-sm">
			<span class="block text-surface-600-400">{m.portalContactEmail()}</span>
			<input
				type="email"
				bind:value={$settingsData.branding.contact_email}
				class="input rounded-md"
			/>
		</label>
		<label class="block text-sm sm:col-span-2">
			<span class="block text-surface-600-400">{m.portalIntroduction()}</span>
			<textarea
				bind:value={$settingsData.branding.description}
				maxlength="1000"
				rows="3"
				class="textarea rounded-md"
			></textarea>
		</label>
		<label class="block text-sm">
			<span class="block text-surface-600-400">{m.logoUrl()}</span>
			<input
				bind:value={$settingsData.branding.logo_url}
				placeholder="https://…"
				class="input rounded-md"
			/>
			{#if page.data.clientSettings}
				<span class="text-xs text-surface-600-400">{m.portalLogoHelp()}</span>
			{/if}
		</label>
		<div class="text-sm">
			<label for="portal-accent" class="block text-surface-600-400">{m.accentColor()}</label>
			<input
				id="portal-accent"
				type="color"
				value={$settingsData.branding.accent_color || DEFAULT_ACCENT_HEX}
				oninput={(e) => ($settingsData.branding.accent_color = e.currentTarget.value)}
				class="input h-10 w-16 rounded-md p-1 align-middle"
			/>
			{#if $settingsData.branding.accent_color}
				<button
					type="button"
					onclick={() => ($settingsData.branding.accent_color = '')}
					class="btn btn-sm preset-tonal ml-2">{m.resetToDefault()}</button
				>
			{/if}
		</div>
	</div>
{/snippet}

{#snippet trustCenter()}
	<label class="flex items-center gap-2 text-sm">
		<input type="checkbox" bind:checked={$settingsData.is_primary} class="checkbox" />
		{m.primaryPortal()}
	</label>
	<p class="text-xs text-surface-600-400">{m.primaryPortalHelp()}</p>
	{#if $settingsData.is_primary}
		<label class="flex items-center gap-2 text-sm">
			<input type="checkbox" bind:checked={$settingsData.branding.indexable} class="checkbox" />
			{m.portalAllowIndexing()}
		</label>
		<p class="text-xs text-surface-600-400">{m.portalAllowIndexingHelp()}</p>
	{/if}
{/snippet}

{#snippet availability()}
	<label class="flex items-center gap-2 text-sm">
		<input type="checkbox" bind:checked={$settingsData.enabled} class="checkbox" />
		{m.enabled()}
	</label>
	<p class="text-xs text-surface-600-400">{m.portalEnabledHelp()}</p>
	<label class="flex items-center gap-2 text-sm">
		<input type="checkbox" bind:checked={$settingsData.is_public} class="checkbox" />
		{m.makePublic()}
	</label>
	<p class="text-xs text-surface-600-400">{m.makePublicHelp()}</p>
{/snippet}

<!-- Two columns of about the same height. They follow the saved kind, so nothing moves while the box is being ticked. -->
<div class="grid items-start gap-6 2xl:grid-cols-2">
	{#if portal.is_public}
		<div class="min-w-0 space-y-6">
			{#if $settingsData.is_public}
				{@render panel(m.portalPublicPage(), publicPage)}
				<DocumentsOnRequestSettings {superform} />
			{/if}
			{@render panel(m.portalInsideApp(), insideApp)}
		</div>
		<div class="min-w-0 space-y-6">
			{#if portal.public_token}{@render panel(m.publicLink(), link)}{/if}
			{#if $settingsData.is_public}{@render panel(m.trustCenter(), trustCenter)}{/if}
			{@render panel(m.portalAvailability(), availability)}
		</div>
	{:else}
		<div class="min-w-0 space-y-6">
			{@render panel(m.portalInsideApp(), insideApp)}
			{@render panel(m.portalAvailability(), availability)}
		</div>
		{#if $settingsData.is_public}
			<div class="min-w-0 space-y-6">
				{@render panel(m.portalPublicPage(), publicPage)}
				<DocumentsOnRequestSettings {superform} />
				{@render panel(m.trustCenter(), trustCenter)}
			</div>
		{/if}
	{/if}
</div>

{#snippet link()}
	<p class="text-xs text-surface-600-400">{m.publicLinkHelp()}</p>
	{#if !published || !portal.enabled}
		<p class="text-sm text-warning-900-100">{m.portalLinkOffline()}</p>
	{/if}
	<div class="flex items-center gap-2">
		<input readonly value={publicUrl} class="input rounded-md text-sm grow font-mono" />
		{#if published && portal.enabled}
			<a
				href={`/trust/${portal.public_token}`}
				target="_blank"
				rel="noopener"
				class="btn btn-sm preset-tonal"
				aria-label={m.open()}><i class="fa-solid fa-arrow-up-right-from-square"></i></a
			>
		{/if}
		<button type="button" onclick={copyLink} class="btn btn-sm preset-tonal" aria-label={m.copy()}
			><i class="fa-solid fa-copy"></i></button
		>
	</div>
	<form method="POST" action="?/regeneratePublicToken" use:enhance={regenEnhance}>
		<button type="button" onclick={regenerate} class="btn btn-sm preset-tonal-error">
			<i class="fa-solid fa-rotate mr-1"></i>{m.regenerateLink()}
		</button>
	</form>

	{#if portal.is_primary}
		<div class="border-t border-surface-200-800 pt-3">
			<p class="text-xs text-surface-600-400">{m.vanityUrlHelp()}</p>
			<div class="mt-2 flex items-center gap-2">
				<input readonly value={`${origin}/trust`} class="input rounded-md text-sm grow font-mono" />
				<a
					href="/trust"
					target="_blank"
					rel="noopener"
					class="btn btn-sm preset-tonal"
					aria-label={m.open()}><i class="fa-solid fa-arrow-up-right-from-square"></i></a
				>
			</div>
		</div>
	{/if}
{/snippet}
