<script lang="ts">
	import { run } from 'svelte/legacy';

	// Most of the app wide CSS should be put in this file
	import '../app.css';

	import '@fortawesome/fontawesome-free/css/all.min.css';
	import { browser } from '$app/env';
	import { onMount } from 'svelte';

	import { Toaster } from 'svelte-sonner';
	import { LocaleProvider } from '@skeletonlabs/skeleton-svelte';
	import { getLocale, getTextDirection } from '#paraglide/runtime.js';
	import { afterNavigate } from '$app/navigation';
	import { revealActiveTabs } from '#lib/utils/tabs.js';
	import Modal from '#lib/components/Modals/Modal.svelte';
	import DisplayJSONModal from '#lib/components/Modals/DisplayJSONModal.svelte';
	import CreateModal from '#lib/components/Modals/CreateModal.svelte';
	import DeleteConfirmModal from '#lib/components/Modals/DeleteConfirmModal.svelte';
	import { initializeModalStore, type ModalComponent } from '#lib/components/Modals/stores.js';
	import {
		initializeToastStore,
		getToastStore,
		type ToastSettings
	} from '#lib/components/Toast/stores.js';

	import { getFlash } from 'sveltekit-flash-message';
	import { page } from '$app/state';
	import { clientSideToast } from '#lib/utils/stores.js';
	import { isBelowMd } from '#lib/utils/viewport.js';

	initializeModalStore();
	initializeToastStore();

	const flash = getFlash(page);
	const toastStore = getToastStore();

	// Tab bars that overflow keep the selected tab in view (deep links like ?tab=custom).
	afterNavigate(() => requestAnimationFrame(() => revealActiveTabs()));

	const toast = (message: string, options: Omit<ToastSettings, 'message'>) => {
		const t: ToastSettings = { message, ...options };

		toastStore.trigger(t);
	};

	interface FlashMessage {
		message: string;
		type: 'success' | 'error' | 'warning' | 'info';
		timeout?: number;
		autohide?: boolean;
	}

	function handleToast(flash: FlashMessage | undefined) {
		if (!flash) return;

		const background =
			flash.type == 'success'
				? 'preset-filled-success-500'
				: flash.type === 'error'
					? 'preset-filled-error-500'
					: flash.type == 'warning'
						? 'preset-filled-warning-500'
						: 'preset-filled-primary-500';

		const toastOptions: Omit<ToastSettings, 'message'> = {
			background
		};

		if (flash.timeout !== undefined) {
			toastOptions.timeout = flash.timeout;
		}
		if (flash.autohide !== undefined) {
			toastOptions.autohide = flash.autohide;
		}

		toast(flash.message, toastOptions);
	}

	clientSideToast.subscribe((flash) => {
		handleToast(flash);
		clientSideToast.set(undefined);
	});

	flash.subscribe(($flash) => {
		handleToast($flash);
		// Clearing the flash message could sometimes
		// be required here to avoid double-toasting.
		flash.set(undefined);
	});

	const modalRegistry: Record<string, ModalComponent> = {
		// Set a unique modal ID, then pass the component reference
		displayJSONModal: { ref: DisplayJSONModal },
		createModal: { ref: CreateModal },
		deleteConfirmModal: { ref: DeleteConfirmModal }
	};

	import { persisted } from 'svelte-persisted-store';
	interface Props {
		children?: import('svelte').Snippet;
	}

	let { children }: Props = $props();

	// const faviconB64 = persisted('favicon', {
	// 	data: '',
	// 	hash: '',
	// 	mimeType: ''
	// });

	const clientSettings = $derived(page.data.clientSettings);
	// Empty when none is uploaded or hidden from this viewer: serve the static
	// icon instead of asking the backend for a favicon it would 404 on.
	const customFavicon = $derived(Boolean(clientSettings?.settings?.favicon));
	// let favicon = $state($faviconB64?.hash ? `data:${$faviconB64?.mimeType};base64, ${$faviconB64?.data}` : undefined);
	// let faviconHash = $derived(clientSettings?.settings?.favicon_hash);
	//
	//  if (typeof window !== 'undefined') {
	// 	// stash the value...
	// 	const _favicon = favicon;
	//
	// 	// unset it...
	// 	favicon = undefined;
	//
	// 	$effect(() => {
	// 		// ...and reset after we've mounted
	//      // IMPORTANT: if show_images_unauthenticated is true, we show the favicon
	//      if (clientSettings?.settings?.show_images_unauthenticated || $page.data?.user) {
	//          favicon = _favicon;
	//          return;
	//      }
	//      favicon = '/favicon.ico';
	// 	});
	// }
	//
	// onMount(async () => {
	// 	if (!clientSettings?.settings?.favicon) {
	// 		return;
	// 	}
	// 	if (faviconHash !== $faviconB64?.hash) {
	// 		console.log('favicon changed, fetching new favicon...');
	// 		const newfavicon = await fetch(`/settings/client-settings/favicon`).then((res) => res.json());
	// 		faviconB64.set({ data: newfavicon.data, hash: faviconHash, mimeType: newfavicon.mime_type });
	// 	}
	// });

	onMount(() => {
		document.body.dataset.hydrated = 'true';
	});

	// Signing in switches to the user's language without a page load.
	$effect(() => {
		document.documentElement.lang = getLocale();
		document.documentElement.dir = getTextDirection();
	});
</script>

<svelte:head>
	<link
		rel="icon"
		type={customFavicon
			? (clientSettings.settings.favicon_mime_type ?? 'image/x-icon')
			: 'image/x-icon'}
		href={customFavicon ? '/favicon' : '/favicon.ico'}
	/>
</svelte:head>

<LocaleProvider locale={getLocale()}>
	<Modal components={modalRegistry} />
	<!-- offset clears the ChatWidget button (fixed bottom-6 right-6, 56px) -->
	<Toaster
		position={$isBelowMd ? 'top-center' : 'bottom-right'}
		offset={{ bottom: 96, right: 24 }}
		visibleToasts={3}
		gap={10}
	/>
	{@render children?.()}
</LocaleProvider>

{#if $flash}
	{@const bg = $flash.type == 'success' ? '#3D9970' : '#FF4136'}
	<div style:background-color={bg} class="flash">{$flash.message}</div>
{/if}
