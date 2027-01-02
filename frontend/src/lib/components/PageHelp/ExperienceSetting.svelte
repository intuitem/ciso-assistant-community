<script lang="ts">
	import { refreshAll } from '$app/navigation';
	import { page } from '$app/state';
	import { m } from '#paraglide/messages.js';
	import type { Experience } from '#lib/utils/page-help.js';
	import ExperiencePicker from './ExperiencePicker.svelte';

	// What is being saved; the saved value itself always comes from the page data.
	let saving = $state<Experience>();
	let failed = $state(false);

	async function save(value: Experience) {
		saving = value;
		const response = await fetch('/fe-api/user-preferences', {
			method: 'PATCH',
			body: JSON.stringify({ ui: { experience: value } })
		}).catch(() => null);
		failed = !response?.ok;
		try {
			if (!failed) await refreshAll();
		} finally {
			saving = undefined;
		}
	}
</script>

<ExperiencePicker
	value={saving ?? page.data.user?.preferences?.ui?.experience}
	disabled={Boolean(saving)}
	onselect={save}
/>
{#if failed}
	<p role="alert" class="text-sm text-error-600-400">{m.setupFailed()}</p>
{/if}
