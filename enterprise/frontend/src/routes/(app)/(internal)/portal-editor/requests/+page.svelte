<script lang="ts">
	import { GHOST_DELETE, NEUTRAL } from '#lib/components/PortalEditor/styles.js';
	import { enhance } from '$app/forms';
	import { m } from '#paraglide/messages.js';
	import { getLocale } from '#paraglide/runtime.js';
	import { getModalStore } from '#lib/components/Modals/stores.js';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import { confirmDeleteForm, savedToastEnhance } from '#lib/utils/portalActions.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	const modalStore = getModalStore();
	const toast = getToastStore();

	const day = (value: string) => new Date(value).toLocaleDateString(getLocale());
	const statusOf = (r: any) =>
		r.status === 'approved' && new Date(r.expires_at) < new Date() ? 'expired' : r.status;
	const BADGES: Record<string, string> = {
		pending: 'bg-warning-500/15 text-warning-800 dark:text-warning-300',
		approved: 'bg-success-500/15 text-success-800 dark:text-success-300'
	};
</script>

{#snippet answer(r: any, action: string, label: string, style: string)}
	<form method="POST" action="?/{action}" use:enhance={savedToastEnhance(toast)}>
		<input type="hidden" name="id" value={r.id} />
		<button class="btn btn-sm {style}" aria-label="{label} {r.document_name}, {r.email}"
			>{label}</button
		>
	</form>
{/snippet}

<div class="space-y-6">
	<div class="flex items-center gap-3">
		<a href="/portal-editor" class="btn-icon btn-sm {NEUTRAL} shrink-0" aria-label={m.back()}>
			<i class="fa-solid fa-arrow-left"></i>
		</a>
		<h1 class="text-xl font-bold">{m.accessRequests()}</h1>
	</div>
	<p class="max-w-prose text-sm text-surface-600-400">{m.accessRequestsHelp()}</p>

	<section
		class="overflow-x-auto rounded-xl border border-surface-300-700 bg-white shadow-md dark:bg-surface-950"
	>
		{#if data.requests.length}
			<table class="w-full text-left text-sm">
				<thead>
					<tr class="border-b border-surface-300-700 bg-primary-500/10 dark:bg-primary-500/20">
						<th class="px-4 py-3 font-bold first:pl-6">{m.requester()}</th>
						<th class="px-4 py-3 font-bold first:pl-6">{m.document()}</th>
						<th class="px-4 py-3 font-bold first:pl-6">{m.requestedOn()}</th>
						<th class="px-4 py-3 font-bold first:pl-6">{m.status()}</th>
						<th class="px-4 py-3 font-bold first:pl-6">{m.downloadCount()}</th>
						<th class="py-3 pr-6"></th>
					</tr>
				</thead>
				<tbody class="divide-y divide-surface-200-800">
					{#each data.requests as r (r.id)}
						{@const status = statusOf(r)}
						<tr class="align-top hover:bg-primary-500/5">
							<td class="px-4 py-3 first:pl-6">
								<div class="font-medium">{r.name}</div>
								<div class="text-surface-600-400">{r.company}</div>
								<div class="text-surface-600-400">{r.email}</div>
							</td>
							<td class="px-4 py-3 first:pl-6">
								<div class="font-medium">{r.document_name}</div>
								<div class="text-surface-600-400">{r.portal_name}</div>
								{#if r.accepted_terms}
									<details class="mt-1 max-w-md">
										<summary class="cursor-pointer text-surface-600-400"
											>{m.confidentialityTerms()}</summary
										>
										<p class="mt-1 whitespace-pre-line">{r.accepted_terms}</p>
									</details>
								{/if}
							</td>
							<td class="px-4 py-3 first:pl-6 whitespace-nowrap">{day(r.accepted_at)}</td>
							<td class="px-4 py-3 first:pl-6 whitespace-nowrap">
								<span
									class="rounded-full px-2 py-0.5 text-xs {BADGES[status] ??
										'bg-surface-200-800 text-surface-700-300'}">{safeTranslate(status)}</span
								>
								{#if status === 'approved'}
									<div class="mt-1 text-surface-600-400">
										{m.expiresOn({ date: day(r.expires_at) })}
									</div>
								{/if}
								{#if r.decided_by}
									<div class="mt-1 text-surface-600-400">{r.decided_by.str}</div>
								{/if}
							</td>
							<td class="px-4 py-3 first:pl-6">
								{r.download_count}
								{#if r.last_downloaded_at}
									<div class="whitespace-nowrap text-surface-600-400">
										{day(r.last_downloaded_at)}
									</div>
								{/if}
							</td>
							<td class="py-3 pr-6">
								<div class="flex justify-end gap-2">
									{#if status === 'pending'}
										{@render answer(r, 'approve', m.approve(), 'preset-filled-primary-500')}
										{@render answer(r, 'reject', m.reject(), NEUTRAL)}
									{:else if status === 'approved'}
										{@render answer(r, 'revoke', m.revoke(), NEUTRAL)}
									{/if}
									<form method="POST" action="?/delete" use:enhance={savedToastEnhance(toast)}>
										<input type="hidden" name="id" value={r.id} />
										<button
											type="button"
											onclick={(e) => confirmDeleteForm(modalStore, e, r.email)}
											class={GHOST_DELETE}
											aria-label="{m.delete()} {r.document_name}, {r.email}"
											title={m.delete()}><i class="fa-solid fa-trash"></i></button
										>
									</form>
								</div>
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		{:else}
			<p class="px-6 py-4 text-sm text-surface-600-400">{m.noAccessRequests()}</p>
		{/if}
	</section>
</div>
