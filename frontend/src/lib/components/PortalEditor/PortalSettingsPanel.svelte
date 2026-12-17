<script lang="ts">
	import { enhance } from '$app/forms';
	import { m } from '#paraglide/messages.js';
	import AutocompleteSelect from '#lib/components/Forms/AutocompleteSelect.svelte';
	import { savedToastEnhance } from '#lib/utils/portalActions.js';
	import { DEFAULT_ACCENT_HEX } from '#lib/utils/trustPortal.js';

	let {
		superform,
		portal,
		origin,
		toast
	}: { superform: any; portal: any; origin: string; toast: any } = $props();

	const { form: settingsData, enhance: settingsEnhance } = superform;
	const regenEnhance = savedToastEnhance(toast);
	const LOGO_TYPES = ['image/png', 'image/jpeg', 'image/webp', 'image/svg+xml'];
	const LOGO_MAX_BYTES = 100_000; // same limit as the backend

	function uploadLogo(e: Event) {
		const input = e.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		input.value = '';
		if (!file) return;
		const refuse = () =>
			toast.trigger({ message: m.portalLogoInvalid(), background: 'preset-filled-error-500' });
		if (!LOGO_TYPES.includes(file.type) || file.size > LOGO_MAX_BYTES) return refuse();
		const reader = new FileReader();
		reader.onerror = refuse;
		reader.onload = () => ($settingsData.branding.logo_data = reader.result as string);
		reader.readAsDataURL(file);
	}

	const publicUrl = $derived(`${origin}/trust/${portal.public_token}`);
</script>

<form
	method="POST"
	action="?/updateSettings"
	use:settingsEnhance
	class="card bg-surface-50-950 p-6 space-y-5 max-w-4xl"
>
	<label class="flex items-center gap-2 text-sm">
		<input type="checkbox" bind:checked={$settingsData.enabled} class="checkbox" />
		{m.enabled()}
	</label>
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

	<hr class="border-surface-200-800" />

	<div class="space-y-4">
		<div class="flex items-center gap-2">
			<i class="fa-solid fa-globe text-surface-400"></i>
			<h3 class="font-semibold text-surface-800-200">{m.trustCenter()}</h3>
		</div>
		<label class="flex items-center gap-2 text-sm">
			<input type="checkbox" bind:checked={$settingsData.is_public} class="checkbox" />
			{m.makePublic()}
		</label>
		<p class="text-xs text-surface-600-400">{m.makePublicHelp()}</p>

		{#if $settingsData.is_public}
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
				<div class="text-sm">
					<span class="block text-surface-600-400">{m.logo()}</span>
					<div class="flex min-h-10 flex-wrap items-center gap-3">
						{#if $settingsData.branding.logo_data}
							<img
								src={$settingsData.branding.logo_data}
								alt={m.logo()}
								class="h-10 max-w-48 rounded-md bg-white object-contain p-1"
							/>
							<button
								type="button"
								onclick={() => ($settingsData.branding.logo_data = '')}
								class="btn btn-sm preset-tonal-error">{m.remove()}</button
							>
						{/if}
						<label class="btn btn-sm preset-tonal cursor-pointer focus-within:ring-2">
							<i class="fa-solid fa-upload mr-1"></i>{$settingsData.branding.logo_data
								? m.replace()
								: m.upload()}
							<input
								type="file"
								accept={LOGO_TYPES.join(',')}
								onchange={uploadLogo}
								class="sr-only"
							/>
						</label>
					</div>
					<p class="mt-1 text-xs text-surface-600-400">{m.portalLogoHelp()}</p>
				</div>
				{#if !$settingsData.branding.logo_data}
					<label class="block text-sm">
						<span class="block text-surface-600-400">{m.logoUrl()}</span>
						<input
							bind:value={$settingsData.branding.logo_url}
							placeholder="https://…"
							class="input rounded-md"
						/>
					</label>
				{/if}
				<label class="block text-sm">
					<span class="block text-surface-600-400">{m.accentColor()}</span>
					<input
						type="color"
						value={$settingsData.branding.accent_color || DEFAULT_ACCENT_HEX}
						oninput={(e) => ($settingsData.branding.accent_color = e.currentTarget.value)}
						class="input h-10 rounded-md p-1"
					/>
				</label>
			</div>

			<hr class="border-surface-200-800" />

			<h4 class="font-semibold text-surface-800-200">{m.documentsOnRequest()}</h4>
			<label class="block text-sm">
				<span class="block text-surface-600-400">{m.confidentialityTerms()}</span>
				<textarea
					bind:value={$settingsData.access_terms}
					maxlength="5000"
					rows="4"
					class="textarea rounded-md"
				></textarea>
				<span class="text-xs text-surface-600-400">{m.confidentialityTermsHelp()}</span>
			</label>
			<label class="block max-w-xs text-sm">
				<span class="block text-surface-600-400">{m.accessLinkDuration()}</span>
				<select bind:value={$settingsData.access_link_days} class="select rounded-md">
					{#each [7, 14, 30] as count}
						<option value={count}>{m.accessLinkDays({ count })}</option>
					{/each}
				</select>
			</label>
		{/if}
	</div>

	<button class="btn preset-filled-primary-500">{m.save()}</button>
</form>

{#if portal.is_public && portal.public_token}
	<div class="card bg-surface-50-950 p-6 space-y-3 max-w-4xl mt-4">
		<h3 class="font-semibold text-surface-800-200">{m.publicLink()}</h3>
		<p class="text-xs text-surface-600-400">{m.publicLinkHelp()}</p>
		<div class="flex items-center gap-2">
			<input readonly value={publicUrl} class="input rounded-md text-sm grow font-mono" />
			<a
				href={`/trust/${portal.public_token}`}
				target="_blank"
				rel="noopener"
				class="btn btn-sm preset-tonal"
				aria-label={m.open()}><i class="fa-solid fa-arrow-up-right-from-square"></i></a
			>
			<button
				type="button"
				onclick={() => navigator.clipboard?.writeText(publicUrl)}
				class="btn btn-sm preset-tonal"
				aria-label={m.copy()}><i class="fa-solid fa-copy"></i></button
			>
		</div>
		<form method="POST" action="?/regeneratePublicToken" use:enhance={regenEnhance}>
			<button class="btn btn-sm preset-tonal-error">
				<i class="fa-solid fa-rotate mr-1"></i>{m.regenerateLink()}
			</button>
		</form>

		{#if portal.is_primary}
			<div class="border-t border-surface-200-800 pt-3">
				<p class="text-xs text-surface-600-400">{m.vanityUrlHelp()}</p>
				<div class="mt-2 flex items-center gap-2">
					<input
						readonly
						value={`${origin}/trust`}
						class="input rounded-md text-sm grow font-mono"
					/>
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
	</div>
{/if}
