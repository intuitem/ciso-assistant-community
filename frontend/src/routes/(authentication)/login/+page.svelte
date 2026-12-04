<script lang="ts">
	import type { ActionData, PageData } from './$types';
	import Logo from '#lib/components/Logo/Logo.svelte';
	import Greetings from './Greetings.svelte';
	import FormCard from './FormCard.svelte';
	import { m } from '#paraglide/messages.js';
	import { IS_ENTERPRISE } from '#lib/utils/constants.js';

	interface Props {
		data: PageData;
		form: ActionData;
	}

	let { data, form }: Props = $props();

	const clientName: string = $derived(
		IS_ENTERPRISE ? (data.clientSettings?.settings?.name ?? '') : ''
	);
</script>

<svelte:head>
	<title>{clientName || 'CISO Assistant'} | {m.login()}</title>
</svelte:head>

<main class="lg:relative h-screen bg-surface-200-800">
	<div class="lg:absolute top-5 lg:left-5 flex justify-center">
		<div class="flex justify-center flex-row max-w-48 space-x-4 pb-3">
			{#if clientName === ""}
				<Logo />
			{/if}
		</div>
	</div>
	<div
		class="lg:absolute lg:top-1/2 lg:left-1/2 w-full transform lg:-translate-x-1/2 lg:-translate-y-1/2"
	>
		<div class="flex flex-col lg:flex-row w-full lg:pr-8 space-y-4 lg:space-y-0 lg:space-x-4">
			<Greetings />
			<div class="flex justify-center lg:pr-5 items-center w-full lg:w-2/5">
				<FormCard {data} {form} />
			</div>
		</div>
	</div>
</main>
