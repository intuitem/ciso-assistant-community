<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { m } from '#paraglide/messages.js';
	import { filesOnRequest, startsWithCertifications } from '#lib/utils/trustPortal.js';
	import AccessDialog from './AccessDialog.svelte';
	import TrustSections from './TrustSections.svelte';
	import TrustShell from './TrustShell.svelte';

	let {
		portal,
		token,
		preview = false
	}: {
		portal: { name: string; branding?: any; sections?: any[]; access?: any };
		token?: string;
		/** Shown inside the editor: nothing can be requested, and the app keeps its title. */
		preview?: boolean;
	} = $props();

	const branding = $derived(portal.branding ?? {});
	const sections = $derived((portal.sections ?? []).filter((s) => s.items?.length));
	const strip = $derived(startsWithCertifications(sections));
	const files = $derived(portal.access?.available ? filesOnRequest(sections) : []);
	let dialog = $state<AccessDialog>();
	const anchors = $derived(
		sections.map((s, i) => ({ title: s.title, href: `#section-${i}` })).filter((a) => a.title)
	);

	// `?request=<id>` opens the form on one document, so the address can be sent to a prospect.
	onMount(() => {
		if (preview) return;
		const id = new URLSearchParams(location.search).get('request');
		const file = id && files.find((f) => f.document.request_id === id);
		if (file) dialog?.open(file);
	});
	const showInAddress = (id?: string) => {
		const url = new URL(location.href);
		if (id) url.searchParams.set('request', id);
		else url.searchParams.delete('request');
		if (url.href !== location.href) goto(url, { shallow: true, replace: true });
	};
	const request = (item: any) => {
		if (preview) return;
		showInAddress(item.document.request_id);
		dialog?.open(item);
	};

	// The menu bar takes over the request button once the banner's one is out of sight.
	let bannerButton = $state<HTMLElement>();
	let bannerButtonVisible = $state(true);
	$effect(() => {
		if (!bannerButton) return;
		const observer = new IntersectionObserver(
			(entries) => (bannerButtonVisible = entries[entries.length - 1].isIntersecting)
		);
		observer.observe(bannerButton);
		return () => observer.disconnect();
	});
</script>

<svelte:head>
	{#if !preview}
		<title>{portal.name}</title>
		{#if branding.tagline}<meta name="description" content={branding.tagline} />{/if}
	{/if}
</svelte:head>

<TrustShell name={portal.name} {branding}>
	<header class="bg-(--portal-accent) bg-(image:--portal-banner) text-(--portal-on-accent)">
		<div class="mx-auto max-w-5xl px-4 pt-10 sm:px-6 sm:pt-14 {strip ? 'pb-28' : 'pb-10 sm:pb-14'}">
			<h1 class="text-4xl font-bold tracking-tight text-balance break-words sm:text-5xl">
				{portal.name}
			</h1>
			{#if branding.tagline}
				<p class="mt-3 text-xl">{branding.tagline}</p>
			{/if}
			{#if branding.description}
				<p class="mt-4 max-w-prose leading-relaxed whitespace-pre-line">{branding.description}</p>
			{/if}
			{#if branding.contact_email}
				<a
					href="mailto:{encodeURIComponent(branding.contact_email).replace('%40', '@')}"
					class="mt-6 inline-flex items-center gap-2 underline underline-offset-4"
				>
					<i class="fa-solid fa-envelope" aria-hidden="true"></i>{branding.contact_email}
				</a>
			{/if}
			{#if files.length}
				<div class="mt-6">
					<button
						type="button"
						bind:this={bannerButton}
						onclick={() => dialog?.open()}
						class="inline-flex min-h-11 items-center gap-2 rounded-md border border-current px-5 font-medium"
					>
						<i class="fa-solid fa-lock" aria-hidden="true"></i>{m.requestAccess()}
					</button>
				</div>
			{/if}
		</div>
	</header>

	<main class="mx-auto w-full max-w-5xl px-4 pb-16 sm:px-6">
		{#if sections.length}
			<div class={strip || anchors.length > 2 ? '' : 'pt-10'}>
				<TrustSections
					{sections}
					portalToken={token}
					onrequest={files.length ? request : undefined}
				>
					{#snippet nav()}
						{#if anchors.length > 2}
							<div
								class="sticky top-0 z-20 flex items-center gap-4 border-b border-surface-200-800 bg-white dark:bg-surface-950"
							>
								<nav class="flex min-w-0 flex-1 gap-6 overflow-x-auto" aria-label={m.sections()}>
									{#each anchors as anchor}
										<a href={anchor.href} class="shrink-0 py-3.5 text-sm hover:underline"
											>{anchor.title}</a
										>
									{/each}
								</nav>
								{#if files.length && !bannerButtonVisible}
									<button
										type="button"
										onclick={() => dialog?.open()}
										class="min-h-10 shrink-0 rounded-md bg-(--portal-accent) px-4 text-sm font-medium text-(--portal-on-accent)"
										>{m.requestAccess()}</button
									>
								{/if}
							</div>
						{/if}
					{/snippet}
				</TrustSections>
			</div>
		{:else}
			<p class="py-16 text-center text-surface-600-400">{m.trustCenterEmpty()}</p>
		{/if}
	</main>

	{#if files.length && !preview}
		<AccessDialog
			bind:this={dialog}
			access={portal.access}
			{files}
			portalToken={token}
			onclose={() => showInAddress()}
		/>
	{/if}
</TrustShell>
