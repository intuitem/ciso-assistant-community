<script lang="ts">
	import { onMount, tick, untrack } from 'svelte';
	import { afterNavigate } from '$app/navigation';
	import SideBarFooter from './SideBarFooter.svelte';
	import SideBarHeader from './SideBarHeader.svelte';
	import SideBarNavigation from './SideBarNavigation.svelte';
	import SideBarToggle from './SideBarToggle.svelte';
	import { isBelowMd } from '#lib/utils/viewport.js';
	import { writable } from 'svelte/store';

	import { hasPermissionAnywhere, isAccessAllowed } from '#lib/utils/access-control.js';
	import { offersExcelImport } from '#lib/utils/setup-import.js';
	import { getCookie, setCookie } from '#lib/utils/cookies.js';
	import {
		driverInstance,
		getStartedTrigger,
		lastAccordionItem,
		tableHandlers
	} from '#lib/utils/stores.js';
	import { m } from '#paraglide/messages.js';

	import { refreshAll } from '$app/navigation';
	import { page } from '$app/state';
	import FirstLoginModal from '#lib/components/Modals/FirstLoginModal.svelte';
	import { breadcrumbs, goto } from '#lib/utils/breadcrumbs.js';
	import { driver } from 'driver.js';
	import 'driver.js/dist/driver.css';
	import { getFlash } from 'sveltekit-flash-message';
	import './driver-custom.css';
	import LoadingSpinner from '../utils/LoadingSpinner.svelte';
	import {
		getModalStore,
		type ModalComponent,
		type ModalSettings
	} from '#lib/components/Modals/stores.js';

	interface Props {
		open: boolean;
		sideBarVisibleItems: Record<string, boolean>;
	}

	let { open = $bindable(), sideBarVisibleItems }: Props = $props();

	const user = page.data?.user;

	const steps = [
		{
			popover: { title: m.tourWelcomeTitle(), description: m.tourWelcomeDescription() }
		},
		{
			element: '#analytics',
			popover: { title: m.tourAnalyticsTitle(), description: m.tourAnalyticsViewDescription() }
		},
		{
			element: '#presets',
			popover: { title: m.presets(), description: m.tourJourneysDescription() }
		},
		{
			element: 'button[type="button"][id$="compliance"]',
			popover: { title: m.tourAuditsTitle(), description: m.tourAuditsDescription() }
		},
		{
			element: 'button[type="button"][id$="risk"]',
			popover: {
				title: m.tourRiskAssessmentTitle(),
				description: m.tourRiskAssessmentDescription()
			}
		},
		{
			element: '#sidebar-more-btn',
			popover: { title: m.tourHelpFinalTitle(), description: m.tourHelpFinalDescription() }
		}
	];

	const modalStore = getModalStore();
	const flash = getFlash(page);

	async function unfinishedJourney() {
		if (sideBarVisibleItems.presets === false || !user?.accessible_domains?.length) return;
		const response = await fetch('/journeys?ordering=-updated_at&limit=10').catch(() => null);
		const journeys = response?.ok ? (await response.json().catch(() => null))?.results : null;
		for (const { id, name, steps } of journeys ?? []) {
			const applicable = (steps ?? []).filter((s: any) => s.status !== 'not_applicable');
			const completed = applicable.filter((s: any) => ['done', 'skipped'].includes(s.status));
			if (completed.length < applicable.length) {
				return { id, name, completed: completed.length, total: applicable.length };
			}
		}
	}

	async function modalFirstLogin(opensByItself = false) {
		const openDialog = modalStore.triggerLater();
		const journey = await unfinishedJourney();
		const tour = {
			label: m.showGuidedTour(),
			description: m.showGuidedTourDescription(),
			action: triggerVisit,
			btnIcon: 'fa-wand-magic-sparkles',
			testId: 'first-login-tour',
			allowed: true
		};
		const loadDemo = {
			label: m.loadDemoData(),
			description: m.loadDemoDataDescription(),
			action: loadDemoDomain,
			btnIcon: 'fa-file-import',
			async: true,
			testId: 'first-login-demo',
			allowed: isAccessAllowed(user, 'add_folder', user?.root_folder_id)
		};
		// Never both: one changes the whole instance, the other only this user's menu.
		const forEveryone = hasPermissionAnywhere(user, 'change_globalsettings');
		const chooseModules = {
			label: m.customizeFeatureFlags(),
			description: forEveryone
				? m.customizeFeatureFlagsDescription()
				: m.customizeMyModulesDescription(),
			action: () => {
				window.location.href = forEveryone
					? '/settings?tab=featureFlags'
					: '/my-profile/settings?tab=modules';
				return true;
			},
			btnIcon: 'fa-sliders',
			testId: 'first-login-modules',
			allowed: forEveryone || !user?.is_third_party
		};
		const modalComponent: ModalComponent = {
			ref: FirstLoginModal,
			props: {
				setDismissed: opensByItself ? setOnboardingDismissed : undefined,
				actions: [
					...(journey
						? [
								{
									label: m.resumeJourney(),
									description: `${journey.name} · ${m.stepsCompleted({
										completed: String(journey.completed),
										total: String(journey.total)
									})}`,
									action: () => {
										window.location.href = `/journeys/${journey.id}`;
										return true;
									},
									btnIcon: 'fa-route',
									testId: 'first-login-resume'
								}
							]
						: []),
					user?.is_admin
						? {
								label: m.setupWizard(),
								description: offersExcelImport
									? m.setupWizardExcelDescription()
									: m.setupWizardDescription(),
								action: () => {
									window.location.href = '/setup';
									return true;
								},
								btnIcon: 'fa-rocket',
								testId: 'first-login-setup'
							}
						: {
								label: m.browsePresets(),
								description: m.browsePresetsDescription(),
								action: () => {
									window.location.href = '/presets';
									return true;
								},
								btnIcon: 'fa-rocket',
								testId: 'first-login-journeys'
							},
					// The tour shows little on an empty instance.
					...(opensByItself ? [loadDemo, chooseModules] : [tour, loadDemo, chooseModules]).filter(
						(action) => action.allowed
					)
				]
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			title: m.firstTimeLoginModalTitle(),
			body: m.firstTimeLoginModalDescription()
		};
		openDialog(modal);
	}

	function setOnboardingDismissed(dismissed: boolean): void {
		fetch('/fe-api/user-preferences', {
			method: 'PATCH',
			body: JSON.stringify({ ui: { onboarding_dismissed: dismissed } }),
			// Picking an action right after may leave the page.
			keepalive: true
		});
	}

	const loading = writable(false);

	async function loadDemoDomain() {
		$loading = true;
		const response = await fetch('/folders/import-dummy/', { method: 'POST' });
		if (!response.ok) {
			const { error } = await response.json().catch(() => ({}));
			if (error === 'demoDataAlreadyLoaded') {
				flash.set({ type: 'error', message: m.demoDataAlreadyImported() });
			} else if (error === 'demoDomainNameTaken') {
				flash.set({ type: 'error', message: m.demoDomainNameTaken() });
			} else {
				flash.set({ type: 'error', message: m.errorOccuredDuringImport() });
			}
			console.error('Failed to load demo data');
			$loading = false;
			return false;
		}
		flash.set({ type: 'success', message: m.successfullyImportedFolder() });

		await goto('/analytics', {
			crumbs: breadcrumbs,
			label: m.analytics(),
			breadcrumbAction: 'replace'
		});

		refreshAll();
		Object.values($tableHandlers).forEach((handler) => {
			handler.invalidate();
		});
		$loading = false;
		return true;
	}

	async function triggerVisit() {
		// Analytics and Journeys are entries of this section.
		lastAccordionItem.set(['overview']);
		await tick();
		const driverObj = driver({
			showProgress: true,
			// A module that is off, or not theirs to see, has no stop.
			steps: steps.filter(({ element }) => !element || document.querySelector(element)),
			popoverClass: 'custom-driver-theme',
			// Mobile: the drawer is open only for the steps inside it. It covers the page otherwise.
			onHighlightStarted: (element) => {
				if (!element || !$isBelowMd) return;
				const inDrawer = !!asideEl?.contains(element);
				if (inDrawer === open) return;
				open = inDrawer;
				// Reposition once the drawer transition (300ms) has ended
				setTimeout(() => driverObj.isActive() && driverObj.refresh(), 350);
			},
			onDestroyed: () => closeDrawer()
		});
		$driverInstance = driverObj;
		driverObj.drive();
		return true;
	}

	onMount(() => {
		const showFirstLoginModal =
			// Not every way to log in sets it: only 'false' means already shown since the last login.
			getCookie('show_first_login_modal') !== 'false' &&
			!user.preferences?.ui?.onboarding_dismissed &&
			user.accessible_domains.length === 0;
		// NOTE: For now, there is only a single guided tour, which is targeted at an administrator.
		// Later, we will have tours for domain managers, analysts etc.
		if (showFirstLoginModal && user.is_admin) {
			modalFirstLogin(true);
		}
		setCookie('show_first_login_modal', 'false');
	});

	// Watch for trigger from the top bar "Get Started" button
	$effect(() => {
		if ($getStartedTrigger) {
			getStartedTrigger.set(false);
			modalFirstLogin();
		}
	});

	let classesSidebarOpen = $derived((open: boolean) => (open ? '' : '-ml-56 pointer-events-none'));

	let rootEl: HTMLElement | undefined = $state();
	let asideEl: HTMLElement | undefined = $state();
	let closeButtonEl: HTMLButtonElement | undefined = $state();
	let entered = $state(false);

	function closeDrawer(restoreFocus = true) {
		if (!open || !$isBelowMd) return;
		open = false;
		const active = document.activeElement;
		if (restoreFocus && (active === document.body || asideEl?.contains(active))) {
			// The header is inert until the next update
			tick().then(() =>
				document.getElementById('sidebar-menu-btn')?.focus({ preventScroll: true })
			);
		}
	}

	// Auto-close the mobile drawer after navigation, without grabbing focus on the first page load
	afterNavigate(({ type }) => {
		closeDrawer(type !== 'enter');
		entered = true;
	});

	// Before the effect below: a window that becomes narrow must not open the drawer over the page
	$effect(() => {
		if ($isBelowMd) untrack(() => closeDrawer(entered));
	});

	// While the mobile drawer is open, the header and the page behind it are inert and do not scroll,
	// and focus moves in. Done here, so that every layout with this sidebar gets it.
	$effect(() => {
		if (!entered || !open || !$isBelowMd) return;
		const behind = [...(rootEl?.parentElement?.children ?? [])].filter(
			(el): el is HTMLElement => el instanceof HTMLElement && el !== rootEl && !el.inert
		);
		for (const el of behind) el.inert = true;
		const overflow = document.body.style.overflow;
		document.body.style.overflow = 'hidden';
		closeButtonEl?.focus({ preventScroll: true });
		return () => {
			for (const el of behind) el.inert = false;
			document.body.style.overflow = overflow;
		};
	});
</script>

<svelte:window
	onkeydown={(e) => {
		if (e.key === 'Escape') closeDrawer();
	}}
/>

<div bind:this={rootEl} data-testid="sidebar" class="sidebar">
	<!-- Backdrop for mobile overlay -->
	{#if open}
		<!-- svelte-ignore a11y_no_static_element_interactions -->
		<div class="fixed inset-0 bg-black/50 z-[60] md:hidden" onclick={() => closeDrawer()}></div>
	{/if}
	<!-- No translate while visible: it would trap the footer's fixed dismissal layer inside the aside -->
	<aside
		bind:this={asideEl}
		id="app-sidebar"
		inert={!open}
		class="flex w-64 shadow fixed h-screen overflow-visible top-0 left-0 z-[70] md:z-20
			transition-transform duration-300 md:transition-all md:duration-300
			{open ? '' : 'max-md:-translate-x-full max-md:rtl:translate-x-full'} {classesSidebarOpen(open)}"
	>
		<nav class="flex-1 flex flex-col overflow-y-auto overflow-x-hidden bg-surface-50-950 py-4 px-3">
			<!-- The menu button is behind the drawer: without this one, only a keyboard or a tap outside closes it -->
			<button
				bind:this={closeButtonEl}
				type="button"
				class="md:hidden print:hidden self-end shrink-0 inline-flex min-h-11 min-w-11 items-center justify-center rounded-lg"
				aria-label={m.close()}
				data-testid="sidebar-close-btn"
				onclick={() => closeDrawer()}
			>
				<i class="fa-solid fa-xmark text-lg" aria-hidden="true"></i>
			</button>
			<SideBarHeader />
			<SideBarNavigation {sideBarVisibleItems} />
			<SideBarFooter on:getStarted={() => modalFirstLogin()} />
		</nav>
	</aside>
	{#if $loading}
		<div
			class="fixed inset-0 flex items-center justify-center bg-surface-50-950 bg-opacity-60 z-1000"
		>
			<div class="flex flex-col items-center space-y-4 p-6 rounded-lg bg-surface-50-950 shadow-lg">
				<LoadingSpinner />

				<p class="text-sm text-surface-700-300 font-medium text-center">
					{m.importingDemoData()}
				</p>

				<p class="text-xs text-surface-600-400 text-center max-w-xs">
					{m.demoEnvironmentBeingPrepared()}
				</p>
			</div>
		</div>
	{/if}

	<SideBarToggle bind:open />
</div>
