<script lang="ts">
	import ciso from '#lib/assets/ciso.svg';
	import cisoPro from '#lib/assets/ciso-pro.svg';
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { persisted } from 'svelte-persisted-store';
	import { IS_ENTERPRISE } from '#lib/utils/constants.js';

	const logoB64 = persisted('logo', {
		data: '',
		hash: '',
		mimeType: ''
	});

	interface Props {
		height?: number;
		width?: number;
	}

	let { height = 200, width = 200 }: Props = $props();

	const clientSettings = page.data.clientSettings;
	let logo: string | undefined = $state();

	onMount(async () => {
		// Custom client logos are enterprise edition (`IS_ENTERPRISE=true`) feature.
		// The community edition always shows the stock icon and has no `/settings/client-settings/logo` route.
		if (!IS_ENTERPRISE) return;
		if (!clientSettings?.settings?.logo) {
			logo = cisoPro;
			return;
		}
		const logoHash = clientSettings.settings.logo_hash;
		if (logoHash !== $logoB64.hash) {
			const newLogo = await fetch(`/settings/client-settings/logo`).then((res) => res.json());
			logoB64.set({ data: newLogo.data, hash: logoHash, mimeType: newLogo.mime_type });
		}
		logo = `data:${$logoB64.mimeType};base64, ${$logoB64.data}`;
	});
</script>

{#if IS_ENTERPRISE}
	<div class="flex flex-col items-center">
		{#if logo}
			<img {width} {height} src={logo} alt="Ciso-assistant icon" data-testid="logo-image" />
		{/if}
		{#if clientSettings?.settings?.name}
			<p class="font-semibold text-center" data-testid="client-name">
				{clientSettings.settings.name}
			</p>
		{/if}
	</div>
{:else}
	<img class="c" {height} {width} src={ciso} alt="Ciso-assistant icon" data-testid="logo-image" />
{/if}
