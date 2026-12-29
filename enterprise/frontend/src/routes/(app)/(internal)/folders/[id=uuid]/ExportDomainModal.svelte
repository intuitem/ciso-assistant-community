<script lang="ts">
	import { m } from '#paraglide/messages.js';

	interface Props {
		parent: any;
		action: string;
	}

	let { parent, action }: Props = $props();
</script>

<!-- A plain GET form: the browser downloads the file and the modal stays open -->
<form
	{action}
	data-sveltekit-reload
	class="card bg-surface-50-950 p-6 w-modal max-w-2xl shadow-xl space-y-4"
	data-testid="domain-export-modal"
>
	<h2 class="text-xl font-bold" data-testid="modal-title">{m.domainExportTitle()}</h2>

	<label class="flex items-start gap-3">
		<input
			type="checkbox"
			class="checkbox mt-1"
			name="include_users"
			value="true"
			aria-describedby="domain-export-include-users-help"
			data-testid="domain-export-include-users"
		/>
		<span class="font-semibold">{m.domainExportIncludeUsers()}</span>
	</label>
	<p id="domain-export-include-users-help" class="text-sm text-surface-600-400">
		{m.domainExportIncludeUsersHelp()}
	</p>

	<footer class="flex justify-end gap-2 pt-2">
		<button type="button" class="btn preset-tonal" onclick={parent.onClose}>{m.close()}</button>
		<button class="btn preset-filled-primary-500" data-testid="domain-export-submit">
			<i class="fa-solid fa-download mr-2" aria-hidden="true"></i>{m.exportButton()}
		</button>
	</footer>
</form>
