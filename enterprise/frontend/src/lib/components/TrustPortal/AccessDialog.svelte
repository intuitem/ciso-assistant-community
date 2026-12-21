<script lang="ts">
	import { tick } from 'svelte';
	import { m } from '#paraglide/messages.js';
	import { getLocale } from '#paraglide/runtime.js';
	import { safeTranslate } from '#lib/utils/i18n.js';

	let {
		access,
		files,
		portalToken,
		onclose
	}: {
		access: { terms: string; terms_version: string };
		files: any[];
		portalToken?: string;
		onclose?: () => void;
	} = $props();

	let dialog: HTMLDialogElement;
	let nameField = $state<HTMLInputElement>();
	let selected = $state<string[]>([]);
	let visitor = $state({ name: '', company: '', email: '' });
	let accepted = $state(false);
	let phase = $state<'form' | 'sending' | 'sent'>('form');
	let problem = $state('');
	let session = 0;

	/** Opens with `item` ticked, or with every file when none is given. */
	export async function open(item?: any) {
		session++;
		selected = (item ? [item] : files).map((f) => f.document.request_id);
		accepted = false;
		phase = 'form';
		problem = '';
		dialog.showModal();
		// Not the first box: it is already ticked, and Space would untick it.
		await tick();
		nameField?.focus();
	}

	async function submit(e: SubmitEvent) {
		e.preventDefault();
		const current = session;
		phase = 'sending';
		problem = '';
		const res = await fetch('/trust/access', {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({
				portal: portalToken,
				...visitor,
				documents: selected,
				terms_version: access.terms_version,
				language: getLocale()
			})
		}).catch(() => null);
		if (current !== session) return;
		if (res?.ok) {
			phase = 'sent';
			return;
		}
		phase = 'form';
		problem =
			res?.status === 409
				? m.accessTermsChanged()
				: res?.status === 429
					? m.accessRequestTooMany()
					: m.accessRequestFailed();
	}
</script>

<dialog
	bind:this={dialog}
	{onclose}
	aria-labelledby="access-title"
	class="m-auto max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] max-w-lg overflow-y-auto rounded-xl bg-white p-6 text-surface-900-100 shadow-xl backdrop:bg-black/50 dark:bg-surface-900"
>
	{#if phase === 'sent'}
		<div role="status">
			<h2 id="access-title" class="text-2xl font-semibold tracking-tight">{m.checkYourInbox()}</h2>
			<p class="mt-2 text-surface-600-400">{m.accessRequestSent()}</p>
		</div>
		<div class="mt-6 flex justify-end">
			<button
				type="button"
				onclick={() => dialog.close()}
				class="min-h-11 rounded-md bg-(--portal-accent) px-5 font-medium text-(--portal-on-accent)"
				>{m.close()}</button
			>
		</div>
	{:else}
		<h2 id="access-title" class="text-2xl font-semibold tracking-tight">{m.requestAccess()}</h2>
		<p class="mt-1 text-surface-600-400">{m.accessRequestIntro()}</p>
		<form onsubmit={submit} class="mt-5 space-y-4">
			<fieldset class="space-y-2">
				<legend class="sr-only">{m.documents()}</legend>
				{#each files as file}
					<label class="flex items-start gap-3">
						<input
							type="checkbox"
							bind:group={selected}
							value={file.document.request_id}
							required={!selected.length}
							class="checkbox mt-1 shrink-0"
						/>
						<span class="min-w-0 break-words">
							{safeTranslate(file.title)}
							{#if file.document.access === 'approval'}
								<span class="block text-sm text-surface-600-400">{m.onRequestWithApproval()}</span>
							{/if}
						</span>
					</label>
				{/each}
			</fieldset>
			<label class="block">
				<span class="text-sm font-medium">{m.name()}</span>
				<input
					bind:this={nameField}
					bind:value={visitor.name}
					required
					maxlength="200"
					autocomplete="name"
					class="input rounded-md"
				/>
			</label>
			<label class="block">
				<span class="text-sm font-medium">{m.company()}</span>
				<input
					bind:value={visitor.company}
					required
					maxlength="200"
					autocomplete="organization"
					class="input rounded-md"
				/>
			</label>
			<label class="block">
				<span class="text-sm font-medium">{m.workEmail()}</span>
				<input
					type="email"
					bind:value={visitor.email}
					required
					maxlength="254"
					autocomplete="email"
					class="input rounded-md"
				/>
			</label>
			{#if access.terms}
				<!-- svelte-ignore a11y_no_noninteractive_tabindex (keyboard users must be able to scroll it) -->
				<div
					tabindex="0"
					role="region"
					aria-label={m.confidentialityTerms()}
					class="max-h-40 overflow-y-auto rounded-md border border-surface-200-800 p-3 text-sm whitespace-pre-line text-surface-700-300"
				>
					{access.terms}
				</div>
				<label class="flex items-start gap-3">
					<input type="checkbox" bind:checked={accepted} required class="checkbox mt-1 shrink-0" />
					<span>{m.acceptAccessTerms()}</span>
				</label>
			{/if}
			<p role="alert" class="text-sm text-error-700 empty:hidden dark:text-error-300">{problem}</p>
			<div class="flex flex-wrap justify-end gap-3">
				<button
					type="button"
					onclick={() => dialog.close()}
					class="min-h-11 rounded-md border border-surface-300-700 px-5 font-medium"
					>{m.cancel()}</button
				>
				<button
					disabled={phase === 'sending'}
					class="min-h-11 rounded-md bg-(--portal-accent) px-5 font-medium text-(--portal-on-accent) disabled:opacity-50"
					>{m.sendAccessRequest()}</button
				>
			</div>
		</form>
	{/if}
</dialog>
