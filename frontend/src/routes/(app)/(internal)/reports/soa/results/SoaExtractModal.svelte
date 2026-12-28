<script lang="ts">
	import { page } from '$app/state';
	import { m } from '#paraglide/messages.js';

	interface Props {
		parent: any;
		organization?: string;
		standard?: string;
		version?: string;
	}

	let { parent, organization = '', standard = '', version = '' }: Props = $props();

	const fields = [
		{ name: 'organization', label: m.organization(), value: organization },
		{ name: 'standard', label: m.standard(), value: standard },
		{ name: 'scope', label: m.soaCertifiedScope(), value: '' },
		{ name: 'version', label: m.version(), value: version },
		{ name: 'certificate', label: m.soaCertificate(), value: '' },
		{ name: 'contact', label: m.soaContact(), value: '' }
	];
	const audit = ['compliance_assessment', 'implementation_groups'];
</script>

<!-- A plain GET form: the modal stays open, so both formats can be downloaded in one go -->
<form
	action="/reports/soa/results/export"
	data-sveltekit-reload
	class="card bg-surface-50-950 p-6 w-modal max-w-2xl shadow-xl space-y-4"
	data-testid="soa-extract-modal"
>
	<h2 class="text-xl font-bold" data-testid="modal-title">{m.soaPublicExtract()}</h2>
	<p class="text-sm text-surface-600-400">{m.soaExtractHelp()}</p>
	<p
		class="text-sm rounded-container border border-amber-300 bg-amber-50 text-amber-900 dark:bg-amber-950 dark:text-amber-100 p-3"
	>
		<i class="fa-solid fa-triangle-exclamation mr-1" aria-hidden="true"></i>
		{m.soaExtractWarning()}
	</p>

	<input type="hidden" name="extract" value="true" />
	{#each audit as name}
		<input type="hidden" {name} value={page.url.searchParams.get(name) ?? ''} />
	{/each}
	{#each fields as field}
		<label class="block text-sm">
			<span class="font-semibold">{field.label}</span>
			<input class="input mt-1" name={field.name} value={field.value} maxlength="500" />
		</label>
	{/each}

	<footer class="flex justify-end gap-2 pt-2">
		<button type="button" class="btn preset-tonal" onclick={parent.onClose}>{m.close()}</button>
		<button class="btn preset-tonal" name="format" value="xlsx" data-testid="soa-extract-xlsx">
			<i class="fa-solid fa-file-excel mr-2"></i>XLSX
		</button>
		<button
			class="btn preset-filled-primary-500"
			name="format"
			value="pdf"
			data-testid="soa-extract-pdf"
		>
			<i class="fa-solid fa-file-pdf mr-2"></i>PDF
		</button>
	</footer>
</form>
