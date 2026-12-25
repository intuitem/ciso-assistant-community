<script lang="ts">
	import ConfirmModal from '#lib/components/Modals/ConfirmModal.svelte';
	import { getModelInfo } from '#lib/utils/crud.js';
	import type { PageData } from './$types';
	import AttachmentPreview from '#lib/components/AttachmentPreview/AttachmentPreview.svelte';
	import { page } from '$app/state';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import DetailView from '#lib/components/DetailView/DetailView.svelte';
	import { m } from '#paraglide/messages.js';
	import { defaults } from 'sveltekit-superforms';
	import { z } from 'zod';
	import { zod4 as zod } from 'sveltekit-superforms/adapters';
	import { canPerformAction } from '#lib/utils/access-control.js';
	import {
		getModalStore,
		type ModalComponent,
		type ModalSettings,
		type ModalStore
	} from '#lib/components/Modals/stores.js';

	interface Props {
		data: PageData;
	}

	let { data }: Props = $props();

	const modalStore: ModalStore = getModalStore();

	function modalConfirm(id: string, name: string, action: string): void {
		const modalComponent: ModalComponent = {
			ref: ConfirmModal,
			props: {
				_form: defaults(
					{ id, urlmodel: 'evidence-revisions' },
					zod(z.object({ id: z.string(), urlmodel: z.string() }))
				),
				schema: zod(z.object({ id: z.string(), urlmodel: z.string() })),
				id: id,
				debug: false,
				URLModel: getModelInfo('evidence-revisions').urlModel,
				formAction: action
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			// Data
			title: m.confirmModalTitle(),
			body: `${m.confirmModalMessage()}: ${name}?`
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

<DetailView {data} />

{#if data.data.attachment}
	<div class="card mt-8 px-6 py-4 bg-surface-50-950 flex flex-col shadow-lg space-y-4">
		<div class="flex flex-row justify-between">
			<h4 class="h4 font-semibold" data-testid="attachment-name-title">
				{data.data.attachment}
			</h4>
			<div class="space-x-2">
				<Anchor
					href={`./${data.data.id}/attachment`}
					class="btn preset-filled-primary-500 h-fit"
					data-testid="attachment-download-button"
					><i class="fa-solid fa-download mr-2"></i> {m.download()}</Anchor
				>
				{#if data.data.timestamped_at}
					<Anchor
						href={`./${data.data.id}/timestamp-token`}
						class="btn preset-tonal-primary h-fit"
						data-testid="timestamp-download-button"
						><i class="fa-solid fa-stamp mr-2"></i> {m.downloadTimestamp()}</Anchor
					>
				{/if}
				{#if canEditObject}
					<button
						onclick={(_) => {
							modalConfirm(data.data.id, data.data.attachment, '?/deleteAttachment');
						}}
						onkeydown={(_) =>
							modalConfirm(data.data.id, data.data.attachment, '?/deleteAttachment')}
						class="btn preset-filled-tertiary-500 h-full"><i class="fa-solid fa-trash"></i></button
					>
				{/if}
			</div>
		</div>
		<AttachmentPreview endpoint={`./${data.data.id}/attachment`} filename={data.data.attachment} />
	</div>
{/if}
