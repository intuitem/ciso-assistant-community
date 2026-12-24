<script lang="ts">
	import { run } from 'svelte/legacy';

	import DetailView from '#lib/components/DetailView/DetailView.svelte';
	import type { PageData, ActionData } from './$types';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { getSecureRedirect } from '#lib/utils/helpers.js';
	import { parseContentDispositionFilename } from '#lib/utils/contentDisposition.js';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import * as m from '#paraglide/messages.js';

	interface Props {
		data: PageData;
		form: ActionData;
	}

	let { data, form }: Props = $props();

	run(() => {
		if (form && form.redirect) {
			goto(getSecureRedirect(form.redirect));
		}
	});

	const toastStore = getToastStore();
	let exporting = $state(false);

	async function exportDomain() {
		exporting = true;
		try {
			const res = await fetch(`${page.url.pathname}/export`, {
				headers: { Accept: 'application/json' }
			});
			if (!res.ok) {
				const body = res.headers.get('content-type')?.includes('application/json')
					? await res.json()
					: null;
				toastStore.trigger({
					message: body?.message ?? m.anErrorOccurred(),
					background: 'preset-filled-error-500'
				});
				return;
			}
			const url = URL.createObjectURL(await res.blob());
			const link = document.createElement('a');
			link.href = url;
			link.download =
				parseContentDispositionFilename(res.headers.get('Content-Disposition') ?? '') ??
				'ciso-assistant-domain-export.bak';
			link.click();
			URL.revokeObjectURL(url);
		} catch (err) {
			console.error('Domain export failed', err);
			toastStore.trigger({ message: m.anErrorOccurred(), background: 'preset-filled-error-500' });
		} finally {
			exporting = false;
		}
	}
</script>

<DetailView {data}>
	{#snippet actions()}
		<div class="flex flex-col space-y-2 justify-end">
			<div class="flex justify-end">
				<button
					type="button"
					class="btn btn-quiet h-fit"
					disabled={exporting}
					onclick={exportDomain}
				>
					<i class="fa-solid {exporting ? 'fa-spinner fa-spin' : 'fa-download'} mr-2 text-sky-500"
					></i>
					{m.exportButton()}
				</button>
			</div>
		</div>
	{/snippet}
</DetailView>
