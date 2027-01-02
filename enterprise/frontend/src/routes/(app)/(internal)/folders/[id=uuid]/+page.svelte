<script lang="ts">
	import { run } from 'svelte/legacy';

	import DetailView from '#lib/components/DetailView/DetailView.svelte';
	import type { PageData, ActionData } from './$types';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { getSecureRedirect } from '#lib/utils/helpers.js';
	import * as m from '#paraglide/messages.js';
	import { getModalStore } from '#lib/components/Modals/stores.js';
	import ExportDomainModal from './ExportDomainModal.svelte';

	interface Props {
		data: PageData;
		form: ActionData;
	}

	let { data, form }: Props = $props();

	const modalStore = getModalStore();

	function openExportModal() {
		modalStore.trigger({
			type: 'component',
			component: { ref: ExportDomainModal, props: { action: `${page.url.pathname}/export` } }
		});
	}

	run(() => {
		if (form && form.redirect) {
			goto(getSecureRedirect(form.redirect));
		}
	});
</script>

<DetailView {data}>
	{#snippet actions()}
		<div class="flex flex-col space-y-2 justify-end">
			<div class="flex justify-end">
				<button
					type="button"
					class="btn btn-quiet h-fit"
					onclick={openExportModal}
					data-testid="export-button"
				>
					<i class="fa-solid fa-download mr-2 text-sky-500"></i>
					{m.exportButton()}
				</button>
			</div>
		</div>
	{/snippet}
</DetailView>
