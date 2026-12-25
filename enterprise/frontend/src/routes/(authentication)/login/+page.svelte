<script lang="ts">
	import type { PageData, ActionData } from './$types';
	import BrandPanel from './BrandPanel.svelte';
	import FormCard from './FormCard.svelte';
	import * as m from '#paraglide/messages.js';
	import ThemeToggle from '#lib/components/ThemeToggle/ThemeToggle.svelte';
	import LanguageSelector from '#lib/components/LanguageSelector/LanguageSelector.svelte';

	interface Props {
		data: PageData;
		form: ActionData;
	}

	let { data, form }: Props = $props();

	const settings = $derived(data.clientSettings.settings);
</script>

<svelte:head>
	<title>{settings.name || 'CISO Assistant'} | {m.login()}</title>
</svelte:head>

<main
	class="flex min-h-screen flex-col bg-surface-200-800 lg:flex-row lg:bg-white lg:dark:bg-surface-950"
>
	<BrandPanel clientName={settings.name} clientLogo={Boolean(settings.logo)} />
	<div class="relative flex flex-1 items-center justify-center p-6 py-20 lg:p-12">
		<div class="absolute top-6 right-6 flex items-center gap-4">
			<ThemeToggle syncToBackend={false} />
			<LanguageSelector />
		</div>
		<div class="w-full max-w-md">
			<FormCard {data} {form} />
		</div>
	</div>
</main>
