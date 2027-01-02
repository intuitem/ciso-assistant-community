<script lang="ts">
	import ModelTable from '#lib/components/ModelTable/ModelTable.svelte';
	import type { PageData } from './$types';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import CreateModal from '#lib/components/Modals/CreateModal.svelte';
	import { m } from '#paraglide/messages.js';
	import { page } from '$app/state';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';

	import {
		getModalStore,
		type ModalComponent,
		type ModalSettings,
		type ModalStore
	} from '#lib/components/Modals/stores.js';

	const modalStore: ModalStore = getModalStore();

	interface Props {
		data: PageData;
	}

	let { data }: Props = $props();

	const URLModel = data.URLModel;

	function modalCreateForm(): void {
		let modalComponent: ModalComponent = {
			ref: CreateModal,
			props: {
				form: data.createForm,
				model: data.model,
				customNameDescription: true
			}
		};
		let modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			// Data
			title: safeTranslate('add-' + data.model.localName)
		};
		modalStore.trigger(modal);
	}

	let activeActivity: string | null = $state(null);
	page.url.searchParams.forEach((value, key) => {
		if (key === 'activity' && value === 'one') {
			activeActivity = 'one';
		} else if (key === 'activity' && value === 'two') {
			activeActivity = 'two';
		} else if (key === 'activity' && value === 'three') {
			activeActivity = 'three';
		}
	});
</script>

<div class="flex items-center justify-between mb-4">
	<Anchor
		breadcrumbAction="push"
		href={`/ebios-rm/${data.data.id}`}
		class="flex items-center space-x-2 text-primary-800-200 hover:text-primary-600-400"
	>
		<i class="fa-solid fa-arrow-left"></i>
		<p>{m.goBackToEbiosRmStudy()}</p>
	</Anchor>
</div>
<div
	class="rounded-xl bg-linear-to-r from-surface-50-950 to-surface-50-950 shadow mb-4 p-2 text-xs text-surface-600-400 whitespace-pre-line ml-auto"
>
	<i class="fa-solid fa-circle-info"></i>
	{m.ebiosOperationalScenarioHelp()}
</div>
<ModelTable
	onEmptyAdd={modalCreateForm}
	source={data.table}
	deleteForm={data.deleteForm}
	{URLModel}
	detailQueryParameter={`activity=${activeActivity}`}
	baseEndpoint="/operational-scenarios?ebios_rm_study={page.params.id}"
>
	{#snippet addButton()}
		<div>
			<span class="inline-flex overflow-hidden rounded-md border bg-surface-50-950 shadow-xs">
				<button
					class="inline-block p-3 btn-mini-primary w-12 focus:relative"
					data-testid="add-button"
					title={safeTranslate('add-' + data.model.localName)}
					onclick={modalCreateForm}
					><i class="fa-solid fa-file-circle-plus"></i>
				</button>
			</span>
		</div>
	{/snippet}
</ModelTable>
