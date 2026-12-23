<script lang="ts">
	import type { ActionData, PageData } from './$types';
	import BrandPanel from './BrandPanel.svelte';
	import FormCard from './FormCard.svelte';
	import { m } from '#paraglide/messages.js';

	interface Props {
		data: PageData;
		form: ActionData;
	}

	let { data, form }: Props = $props();
</script>

<svelte:head>
	<title>CISO Assistant | {m.login()}</title>
</svelte:head>

<main class="h-screen flex flex-col lg:flex-row bg-surface-200-800">
	<BrandPanel />
	<div class="flex-1 flex items-center justify-center p-6 lg:p-12">
		<div class="w-full max-w-md">
			<FormCard {data} {form} />
		</div>
	</div>
</main>
