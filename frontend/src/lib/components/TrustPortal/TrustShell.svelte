<script lang="ts">
	import type { Snippet } from 'svelte';
	import { page } from '$app/state';
	import { m } from '#paraglide/messages.js';
	import { accentStyle, logoSrc } from '#lib/utils/trustPortal.js';

	let {
		name = '',
		branding = {},
		children
	}: { name?: string; branding?: any; children: Snippet } = $props();

	const logo = $derived(logoSrc(branding, page.data.clientSettings?.settings));
</script>

<div
	class="flex min-h-screen flex-col bg-white text-surface-900-100 dark:bg-surface-950"
	style={accentStyle(branding?.accent_color)}
>
	{#if logo}
		<!-- White in dark mode too: most logos are drawn for a light background. -->
		<div class="border-b border-surface-200-800 bg-white text-surface-900">
			<div class="mx-auto flex min-h-18 max-w-5xl items-center px-4 py-3 sm:px-6">
				<img src={logo} alt={name} class="h-10 max-w-full object-contain" />
			</div>
		</div>
	{/if}

	{@render children()}

	<footer class="mt-auto border-t border-surface-200-800 text-sm text-surface-600-400">
		<div class="mx-auto flex max-w-5xl flex-wrap justify-between gap-x-6 gap-y-2 px-4 py-6 sm:px-6">
			<span>{name}</span>
			<span>{m.poweredByCISOAssistant()}</span>
		</div>
	</footer>
</div>
