<script lang="ts">
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { m } from '#paraglide/messages.js';

	const DEFAULT_URL = 'https://api.monservicesecurise.cyber.gouv.fr';
	const toastStore = getToastStore();

	let apiUrl = $state(DEFAULT_URL);
	let apiToken = $state('');
	let hasToken = $state(false);
	let busy = $state(false);

	$effect(() => {
		fetch('/settings/mss')
			.then((res) => (res.ok ? res.json() : { configuration: null }))
			.then(({ configuration }) => {
				if (!configuration) return;
				apiUrl = configuration.api_url || DEFAULT_URL;
				hasToken = configuration.has_api_token;
			})
			.catch(() => {});
	});

	async function save() {
		busy = true;
		try {
			const res = await fetch('/settings/mss', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ api_url: apiUrl, api_token: apiToken })
			});
			const body = await res.json().catch(() => ({}));
			if (!res.ok) {
				toastStore.trigger({
					message: safeTranslate(body.error ?? 'anErrorOccurred'),
					background: 'preset-filled-error-500'
				});
				return;
			}
			if (apiToken) hasToken = true;
			apiToken = '';
			toastStore.trigger({
				message: body.connected ? m.mssConnected() : m.mssNotConnected(),
				background: body.connected ? 'preset-filled-success-500' : 'preset-filled-warning-500'
			});
		} finally {
			busy = false;
		}
	}
</script>

<div class="space-y-4 max-w-2xl">
	<span class="text-surface-600-400 block">{m.mssSettingsDescription()}</span>
	<label class="label">
		<span class="text-sm font-semibold">{m.mssApiUrl()}</span>
		<input class="input" type="url" bind:value={apiUrl} />
	</label>
	<label class="label">
		<span class="text-sm font-semibold">{m.mssApiToken()}</span>
		<input
			class="input"
			type="password"
			autocomplete="off"
			placeholder="mss_live_…"
			bind:value={apiToken}
		/>
		{#if hasToken}
			<span class="text-xs text-surface-600-400">{m.mssApiTokenStored()}</span>
		{/if}
	</label>
	<button
		type="button"
		class="btn preset-filled-primary-500"
		disabled={busy || (!apiToken && !hasToken)}
		onclick={save}>{m.saveAndTest()}</button
	>
</div>
