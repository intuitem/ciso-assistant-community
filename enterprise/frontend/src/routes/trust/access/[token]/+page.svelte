<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import { getLocale } from '#paraglide/runtime.js';
	import TrustShell from '#lib/components/TrustPortal/TrustShell.svelte';
	import { fileLabel } from '#lib/utils/trustPortal.js';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	const access = $derived(data.access);
	const extension = $derived(
		access?.filename.includes('.') ? access.filename.split('.').pop() : ''
	);
</script>

<svelte:head>
	<title>{access?.name ?? m.accessLinkDead()}</title>
</svelte:head>

<TrustShell name={access?.portal.name} branding={access?.portal.branding}>
	<header class="bg-(--portal-accent) bg-(image:--portal-banner) text-(--portal-on-accent)">
		<div class="mx-auto max-w-5xl px-4 py-10 sm:px-6">
			<h1 class="text-3xl font-bold tracking-tight text-balance break-words">
				{access?.name ?? m.accessLinkDead()}
			</h1>
			{#if access}
				<p class="mt-2">
					{[
						fileLabel({ size: access.size, extension }),
						m.expiresOn({
							date: new Date(access.expires_at).toLocaleDateString(getLocale(), {
								dateStyle: 'long'
							})
						})
					]
						.filter(Boolean)
						.join(' · ')}
				</p>
			{/if}
		</div>
	</header>
	<main class="mx-auto w-full max-w-5xl space-y-8 px-4 py-10 sm:px-6">
		{#if access}
			<a
				href="/trust/access/{encodeURIComponent(data.token)}/download"
				download
				data-sveltekit-reload
				class="inline-flex min-h-11 items-center gap-2 rounded-md bg-(--portal-accent) px-5 font-medium text-(--portal-on-accent)"
			>
				<i class="fa-solid fa-download" aria-hidden="true"></i>{m.download()}
			</a>
			{#if access.terms}
				<section>
					<h2 class="text-lg font-semibold">{m.confidentialityTerms()}</h2>
					<p class="mt-1 text-sm whitespace-pre-line text-surface-600-400">{access.terms}</p>
				</section>
			{/if}
		{:else}
			<p>{m.accessLinkDeadHelp()}</p>
		{/if}
	</main>
</TrustShell>
