<script lang="ts">
	import ModelTable from '#lib/components/ModelTable/ModelTable.svelte';
	import type { PageData } from './$types';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import CreateModal from '#lib/components/Modals/CreateModal.svelte';
	import { m } from '#paraglide/messages.js';
	import UpdateModal from '#lib/components/Modals/UpdateModal.svelte';
	import { canPerformAction } from '#lib/utils/access-control.js';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import { page } from '$app/state';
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
				model: data.model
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

	function modalUpdateForm(): void {
		let modalComponent: ModalComponent = {
			ref: UpdateModal,
			props: {
				form: data.updateForm,
				model: data.updatedModel,
				object: data.object,
				context: 'selectAudit',
				customFolder: true
			}
		};
		let modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			// Data
			title: m.selectAudit()
		};
		modalStore.trigger(modal);
	}

	const user = page.data.user;
	const canEditObject: boolean = canPerformAction({
		user,
		action: 'change',
		model: data.model.name,
		domain:
			data.model.name === 'folder'
				? data.data.id
				: (data.data.folder?.id ?? data.data.folder ?? user.root_folder_id)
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
<ModelTable
	onEmptyAdd={modalCreateForm}
	source={data.table}
	deleteForm={data.deleteForm}
	{URLModel}
	forcePreventDelete
	forcePreventEdit
	canSelectObject={canEditObject}
	baseEndpoint="/compliance-assessments?ebios_rm_studies={data.data.id}"
>
	{#snippet selectButton()}
		<div>
			<span class="inline-flex overflow-hidden rounded-md border bg-surface-50-950 shadow-xs">
				<button
					class="inline-block p-3 btn-mini-secondary w-12 focus:relative"
					data-testid="select-button"
					title={m.selectAudit()}
					onclick={modalUpdateForm}
					><i class="fa-solid fa-hand-pointer"></i>
				</button>
			</span>
		</div>
	{/snippet}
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
