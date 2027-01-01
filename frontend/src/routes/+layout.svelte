<script lang="ts">
	import { run } from 'svelte/legacy';
	import { onMount } from 'svelte';

	// Most of the app wide CSS should be put in this file
	import '../app.css';
	import '@fortawesome/fontawesome-free/css/all.min.css';

	import { browser } from '$app/env';

	onMount(() => {
		document.body.dataset.hydrated = 'true';
	});

	import { Toaster } from 'svelte-sonner';
	import { LocaleProvider } from '@skeletonlabs/skeleton-svelte';
	import { getLocale, getTextDirection } from '#paraglide/runtime.js';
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
	import { isBelowMd } from '#lib/utils/viewport.js';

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

	run(() => {
		if (browser && page.url.searchParams.has('refresh')) {
			const url = new URL(page.url.href);
			url.searchParams.delete('refresh');
			window.location.href = url.href;
		}
	});

	// Signing in switches to the user's language without a page load.
	$effect(() => {
		document.documentElement.lang = getLocale();
		document.documentElement.dir = getTextDirection();
	});
</script>

<svelte:head><link rel="icon" href="/favicon.ico" /></svelte:head>
<LocaleProvider locale={getLocale()}>
	<Dialog components={modalRegistry} />
	<!-- offset clears the ChatWidget button (fixed bottom-6 right-6, 56px).
	     Below lg dialogs are sheets at the bottom, so messages come at the top. -->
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
