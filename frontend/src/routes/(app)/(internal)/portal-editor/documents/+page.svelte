<script lang="ts">
	import Panel from '#lib/components/PortalEditor/Panel.svelte';
	import { GHOST, GHOST_DELETE, NEUTRAL } from '#lib/components/PortalEditor/styles.js';
	import { enhance } from '$app/forms';
	import { m } from '#paraglide/messages.js';
	import { getModalStore } from '#lib/components/Modals/stores.js';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import { confirmDeleteForm, savedToastEnhance } from '#lib/utils/portalActions.js';
	import FolderTreeSelect from '#lib/components/Forms/FolderTreeSelect.svelte';
	import { defaults, superForm } from 'sveltekit-superforms';
	import { zod4 as zod } from 'sveltekit-superforms/adapters';
	import { z } from 'zod';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	const modalStore = getModalStore();
	const toast = getToastStore();
	const confirmDelete = (e: MouseEvent, name: string) => confirmDeleteForm(modalStore, e, name);

	// Standalone SPA form backing the hierarchical domain picker (FolderTreeSelect requires
	// a SuperForm). It renders its own hidden <input name="folder">, so the value rides along
	// in this page's multipart upload form without extra mirroring.
	const folderSchema = z.object({ folder: z.string() });
	const folderForm = superForm(defaults({ folder: '' }, zod(folderSchema)), {
		dataType: 'json',
		taintedMessage: false,
		validators: zod(folderSchema),
		SPA: true
	});

	let fromDocument = $state(false);
	let sourceId = $state('');
	let name = $state('');
	const source = $derived(data.sources.find((s: any) => s.id === sourceId));

	const confirmPublish = (e: MouseEvent, doc: any) => {
		const form = (e.currentTarget as HTMLElement).closest('form') as HTMLFormElement;
		const version = doc.source.available_version;
		modalStore.trigger({
			type: 'confirm',
			title: m.publishVersion({ version }),
			body: m.publishVersionConfirm({ version, name: doc.name }),
			buttonTextConfirm: m.publishVersion({ version }),
			response: (confirmed: boolean) => {
				if (confirmed) form.requestSubmit();
			}
		});
	};

	const ACCESS_MODES = [
		{ value: 'public', label: m.documentAccessPublic() },
		{ value: 'request', label: m.onRequest() },
		{ value: 'approval', label: m.onRequestWithApproval() }
	];

	function humanSize(bytes: number) {
		if (!bytes) return '—';
		const units = ['B', 'KB', 'MB', 'GB'];
		let n = bytes;
		let i = 0;
		while (n >= 1024 && i < units.length - 1) {
			n /= 1024;
			i++;
		}
		return `${n.toFixed(n < 10 && i > 0 ? 1 : 0)} ${units[i]}`;
	}
</script>

<div class="space-y-6">
	<div class="flex items-center gap-3">
		<a href="/portal-editor" class="btn-icon btn-sm {NEUTRAL} shrink-0" aria-label={m.back()}>
			<i class="fa-solid fa-arrow-left"></i>
		</a>
		<h1 class="text-xl font-bold">{m.publicDocuments()}</h1>
	</div>
	<p class="text-sm text-surface-600-400">{m.publicDocumentsHelp()}</p>
	{#if data.canEmailLinks !== null}
		<p class="text-sm text-surface-600-400">
			{data.canEmailLinks ? m.documentAccessHelp() : m.documentAccessNeedsEmail()}
		</p>
	{/if}

	<Panel title={m.publishADocument()}>
		<div class="p-6">
			<form
				method="POST"
				action={fromDocument ? '?/publish' : '?/upload'}
				enctype="multipart/form-data"
				use:enhance={savedToastEnhance(toast)}
				class="flex flex-wrap items-end gap-3"
			>
				{#if data.sources.length}
					<label class="text-sm">
						<span class="block font-semibold">{m.publishFrom()}</span>
						<select bind:value={fromDocument} class="select rounded-md text-sm">
							<option value={false}>{m.file()}</option>
							<option value={true}>{m.managedDocumentSource()}</option>
						</select>
					</label>
				{/if}
				{#if fromDocument}
					<label class="text-sm">
						<span class="block font-semibold">{m.document()}</span>
						<select
							name="document"
							required
							bind:value={sourceId}
							onchange={() => (name = source?.name ?? '')}
							class="select max-w-80 rounded-md text-sm"
						>
							<option value="" disabled>{m.chooseDocument()}</option>
							{#each data.sources as s}
								<option value={s.id}
									>{s.label} ({m.publishedVersionNumber({ version: s.version })})</option
								>
							{/each}
						</select>
					</label>
					<input type="hidden" name="version" value={source?.version ?? ''} />
				{/if}
				<label class="text-sm">
					<span class="block font-semibold">{m.name()}</span>
					<input name="name" required bind:value={name} class="input rounded-md text-sm" />
				</label>
				<div class="min-w-56">
					<FolderTreeSelect
						form={folderForm}
						field="folder"
						label={m.domain()}
						writePermission="add_publicdocument"
					/>
				</div>
				{#if !fromDocument}
					<label class="text-sm">
						<span class="block font-semibold">{m.file()}</span>
						<input name="file" type="file" required class="input rounded-md text-sm" />
					</label>
				{/if}
				<button class="btn preset-filled-primary-500">
					<i class="fa-solid fa-upload mr-1"></i>{fromDocument ? m.publish() : m.upload()}
				</button>
			</form>
			{#if fromDocument}
				<p class="mt-3 text-sm text-surface-600-400">{m.publishDocumentHelp()}</p>
				{#if source?.uploaded}
					<p class="mt-1 text-sm text-warning-900-100">{m.uploadedFilePublishedAsIs()}</p>
				{/if}
			{/if}
		</div>
	</Panel>

	<Panel title={m.documents()} count={data.documents.length}>
		<div class="divide-y divide-surface-200-800">
			{#each data.documents as doc}
				<div
					class="flex flex-wrap items-center justify-between gap-2 px-6 py-3 hover:bg-primary-500/5"
				>
					<div class="flex items-center gap-3">
						<i class="fa-solid fa-file text-primary-600-400"></i>
						<span class="font-semibold">{doc.name}</span>
						<span class="text-xs text-surface-600-400">{humanSize(doc.size)}</span>
						{#if doc.source}
							<span class="text-xs text-surface-600-400"
								>{m.publishedVersionNumber({ version: doc.source.version })}</span
							>
							{#if doc.source.available_version === null}
								<span class="text-xs text-warning-900-100">{m.sourceNoLongerPublished()}</span>
							{:else if doc.source.available_version && doc.source.available_version !== doc.source.version}
								<span class="badge preset-tonal-warning text-xs"
									>{m.newVersionAvailable({ version: doc.source.available_version })}</span
								>
							{/if}
						{/if}
					</div>
					<div class="flex flex-wrap items-center gap-2">
						{#if doc.source?.available_version && doc.source.available_version !== doc.source.version}
							{#if doc.source.container}
								<a
									href="/documents/{doc.source.container}/read?doc={doc.source.document}"
									target="_blank"
									rel="noopener"
									class="btn btn-sm {NEUTRAL}">{m.reviewDocument()}</a
								>
							{/if}
							<form
								method="POST"
								action="?/sync"
								use:enhance={savedToastEnhance(toast, { reset: false })}
							>
								<input type="hidden" name="id" value={doc.id} />
								<input type="hidden" name="version" value={doc.source.available_version} />
								<button
									type="button"
									onclick={(e) => confirmPublish(e, doc)}
									class="btn btn-sm preset-filled-primary-500"
									>{m.publishVersion({ version: doc.source.available_version })}</button
								>
							</form>
						{/if}
						{#if data.canEmailLinks !== null || doc.access_mode !== 'public'}
							<form
								method="POST"
								action="?/setAccess"
								use:enhance={savedToastEnhance(toast, { reset: false })}
							>
								<input type="hidden" name="id" value={doc.id} />
								<select
									name="access_mode"
									value={doc.access_mode}
									onchange={(e) => e.currentTarget.form?.requestSubmit()}
									aria-label="{m.documentAccess()} {doc.name}"
									class="select rounded-md text-sm"
								>
									{#each ACCESS_MODES as mode}
										<option
											value={mode.value}
											disabled={mode.value !== 'public' &&
												mode.value !== doc.access_mode &&
												!data.canEmailLinks}>{mode.label}</option
										>
									{/each}
								</select>
							</form>
						{/if}
						<a
							href="/portal-editor/documents/{doc.id}"
							target="_blank"
							rel="noopener"
							class={GHOST}
							aria-label={m.open()}><i class="fa-solid fa-arrow-up-right-from-square"></i></a
						>
						<form
							method="POST"
							action="?/delete"
							use:enhance={() =>
								({ update }) =>
									update({ navigate: false })}
						>
							<input type="hidden" name="id" value={doc.id} />
							<button
								type="button"
								onclick={(e) => confirmDelete(e, doc.name)}
								class={GHOST_DELETE}
								aria-label={m.delete()}
								title={m.delete()}><i class="fa-solid fa-trash"></i></button
							>
						</form>
					</div>
				</div>
			{:else}
				<p class="px-6 py-4 text-sm text-surface-600-400">{m.noPublicDocuments()}</p>
			{/each}
		</div>
	</Panel>
</div>
