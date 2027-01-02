<script lang="ts">
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import { parseContentDispositionFilename } from '#lib/utils/contentDisposition.js';
	import { m } from '#paraglide/messages.js';

	interface Props {
		parent: any;
		action: string;
	}

	let { parent, action }: Props = $props();

	const toastStore = getToastStore();
	let exporting = $state(false);

	async function handleSubmit(event: SubmitEvent & { currentTarget: HTMLFormElement }) {
		event.preventDefault();
		if (exporting) return;
		const includeAssignments = new FormData(event.currentTarget).has('include_assignments');
		exporting = true;
		try {
			const res = await fetch(`${action}${includeAssignments ? '?include_assignments=true' : ''}`);
			if (!res.ok) {
				toastStore.trigger({
					message: res.status === 403 ? m.permissionDenied() : m.exportFailed(),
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
			const hiddenObjects = Number(res.headers.get('X-Hidden-Objects'));
			if (hiddenObjects > 0) {
				toastStore.trigger({
					message: m.domainExportHiddenObjects({ count: hiddenObjects }),
					background: 'preset-filled-warning-500',
					autohide: false
				});
			}
		} catch (err) {
			console.error('Domain export failed', err);
			toastStore.trigger({ message: m.exportFailed(), background: 'preset-filled-error-500' });
		} finally {
			exporting = false;
		}
	}
</script>

<form
	onsubmit={handleSubmit}
	class="card bg-surface-50-950 p-6 w-modal max-w-2xl shadow-xl space-y-4"
	data-testid="domain-export-modal"
>
	<h2 class="text-xl font-bold" data-testid="modal-title">{m.domainExportTitle()}</h2>

	<label class="flex items-start gap-3">
		<input
			type="checkbox"
			class="checkbox mt-1"
			name="include_assignments"
			value="true"
			aria-describedby="domain-export-include-assignments-help"
			data-testid="domain-export-include-assignments"
		/>
		<span class="font-semibold">{m.domainExportIncludeAssignments()}</span>
	</label>
	<p id="domain-export-include-assignments-help" class="text-sm text-surface-600-400">
		{m.domainExportIncludeAssignmentsHelp()}
	</p>

	<footer class="flex justify-end gap-2 pt-2">
		<button type="button" class="btn preset-tonal" onclick={parent.onClose}>{m.close()}</button>
		<button
			class="btn preset-filled-primary-500"
			disabled={exporting}
			data-testid="domain-export-submit"
		>
			<i class="fa-solid {exporting ? 'fa-spinner fa-spin' : 'fa-download'} mr-2" aria-hidden="true"
			></i>{m.exportButton()}
		</button>
	</footer>
</form>
