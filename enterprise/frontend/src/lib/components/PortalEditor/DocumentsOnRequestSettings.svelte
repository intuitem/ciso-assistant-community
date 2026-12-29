<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import Panel from './Panel.svelte';

	let { superform }: { superform: any } = $props();
	const { form: settingsData } = superform;
</script>

<Panel title={m.documentsOnRequest()}>
	<div class="space-y-5 p-6">
		<label class="block text-sm">
			<span class="block text-surface-600-400">{m.confidentialityTerms()}</span>
			<textarea
				bind:value={$settingsData.access_terms}
				maxlength="5000"
				rows="4"
				class="textarea rounded-md"
			></textarea>
			<span class="text-xs text-surface-600-400">{m.confidentialityTermsHelp()}</span>
		</label>
		<label class="block max-w-xs text-sm">
			<span class="block text-surface-600-400">{m.accessLinkDuration()}</span>
			<select bind:value={$settingsData.access_link_days} class="select rounded-md">
				{#each [7, 14, 30] as count}
					<option value={count}>{m.accessLinkDays({ count })}</option>
				{/each}
			</select>
		</label>
	</div>
</Panel>
