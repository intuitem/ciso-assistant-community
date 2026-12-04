<script lang="ts">
	import { run } from 'svelte/legacy';
	import { onMount } from 'svelte';

	// Most of the app wide CSS should be put in this file
	import '../app.css';
	import '@fortawesome/fontawesome-free/css/all.min.css';

	import { browser } from '$app/env';
	import { IS_ENTERPRISE } from '#lib/utils/constants.js';

	onMount(() => {
		document.body.dataset.hydrated = 'true';
	});

	import { Toaster } from 'svelte-sonner';
	import { afterNavigate } from '$app/navigation';
	import { revealActiveTabs } from '#lib/utils/tabs.js';
	import Dialog from '#lib/components/Modals/Modal.svelte';
	import DisplayJSONModal from '#lib/components/Modals/DisplayJSONModal.svelte';
	import CreateModal from '#lib/components/Modals/CreateModal.svelte';
	import DeleteConfirmModal from '#lib/components/Modals/DeleteConfirmModal.svelte';
	import ProblematicScenariosModal from '#lib/components/Modals/ProblematicScenariosModal.svelte';
	import { initializeModalStore, type ModalComponent } from '#lib/components/Modals/stores.js';
	import {
		initializeToastStore,
		getToastStore,
		type ToastSettings
	} from '#lib/components/Toast/stores.js';

	import { getFlash } from 'sveltekit-flash-message';
	import { page } from '$app/state';
	import { clientSideToast } from '#lib/utils/stores.js';

	initializeModalStore();
	initializeToastStore();

	const flash = getFlash(page);
	const toastStore = getToastStore();

	// Tab bars that overflow keep the selected tab in view (deep links like ?tab=custom).
	afterNavigate(() => requestAnimationFrame(() => revealActiveTabs()));

	const toast = (message: string, options: Record<string, string>) => {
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

		const toastOptions: ToastSettings = {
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

	interface Props {
		children?: import('svelte').Snippet;
	}

	let { children }: Props = $props();

	const modalRegistry: Record<string, ModalComponent> = {
		// Set a unique modal ID, then pass the component reference
		displayJSONModal: { ref: DisplayJSONModal },
		createModal: { ref: CreateModal },
		deleteConfirmModal: { ref: DeleteConfirmModal },
		problematicScenariosModal: { ref: ProblematicScenariosModal }
	};

	const clientSettings = $derived(page.data.clientSettings);
	// The custom favicon is an enterprise edition feature.
	const hasCustomFavicon = $derived(IS_ENTERPRISE && Boolean(clientSettings?.settings?.favicon));

	run(() => {
		if (browser && page.url.searchParams.has('refresh')) {
			const url = new URL(page.url.href);
			url.searchParams.delete('refresh');
			window.location.href = url.href;
		}
	});
</script>

<svelte:head>
	<link
		rel="icon"
		type={hasCustomFavicon
			? (clientSettings.settings.favicon_mime_type ?? 'image/x-icon')
			: 'image/x-icon'}
		href={hasCustomFavicon ? '/favicon' : '/favicon.ico'}
	/>
</svelte:head>
<Dialog components={modalRegistry} />
<!-- offset clears the ChatWidget button (fixed bottom-6 right-6, 56px) -->
<Toaster position="bottom-right" offset={{ bottom: 96, right: 24 }} visibleToasts={3} gap={10} />
{@render children?.()}

{#if $flash}
	{@const bg = $flash.type == 'success' ? '#3D9970' : '#FF4136'}
	<div style:background-color={bg} class="flash">{$flash.message}</div>
{/if}
