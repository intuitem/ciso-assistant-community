<script lang="ts">
	import Kbd from '#lib/components/utils/Kbd.svelte';
	import { run } from 'svelte/legacy';

	import CommandPalette from '#lib/components/CommandPalette/CommandPalette.svelte';
	import ThemeToggle from '#lib/components/ThemeToggle/ThemeToggle.svelte';
	import NotificationBell from '#lib/components/NotificationBell/NotificationBell.svelte';
	import PageHelp from '#lib/components/PageHelp/PageHelp.svelte';
	import PageHelpButton from '#lib/components/PageHelp/PageHelpButton.svelte';
	import ChatWidget from '#lib/components/ChatWidget/ChatWidget.svelte';
	import RespondentShell from '#lib/components/RespondentShell/RespondentShell.svelte';
	import { safeTranslate, setUseRiskCategoryLabel } from '#lib/utils/i18n.js';
	import { URL_MODEL_MAP } from '#lib/utils/crud.js';
	import { AppBar } from '@skeletonlabs/skeleton-svelte';
	import '../../app.css';

	import { browser } from '$app/env';
	import { onMount } from 'svelte';
	import { initThemeFromUser } from '#lib/utils/theme.js';
	import { refreshAll } from '$app/navigation';
	import Breadcrumbs from '#lib/components/Breadcrumbs/Breadcrumbs.svelte';
	import MarkdownRenderer from '#lib/components/MarkdownRenderer.svelte';
	import SideBar from '#lib/components/SideBar/SideBar.svelte';
	import FocusModeSelector from '#lib/components/FocusMode/FocusModeSelector.svelte';
	import { deleteCookie, getCookie } from '#lib/utils/cookies.js';
	import {
		clientSideToast,
		pageTitle,
		modelName,
		modelDescription,
		clearFocusMode,
		focusMode
	} from '#lib/utils/stores.js';
	import { m } from '#paraglide/messages.js';
	import { getLocale } from '#paraglide/runtime.js';
	import { formatDateOrDateTime } from '#lib/utils/datetime.js';
	import { page } from '$app/state';
	import type { LayoutData } from './$types';
	import { getModalStore, type ModalStore } from '#lib/components/Modals/stores.js';

	interface Props {
		data: LayoutData;
		form: ActionData;
		sideBarVisibleItems?: any;
		children?: import('svelte').Snippet;
	}

	let {
		data,
		form,
		sideBarVisibleItems = getSidebarVisibleItems(data?.featureflags),
		children
	}: Props = $props();

	let commandPalette: ReturnType<typeof CommandPalette> | undefined = $state();

	let sidebarOpen = $state(true);

	let classesSidebarOpen = $derived((open: boolean) => (open ? 'md:ml-64' : 'md:ml-7'));

	// Apply the theme persisted in the user's server-side preferences (ui.theme).
	// Falls back to localStorage / system preference when no server value is set.
	onMount(() => {
		initThemeFromUser(data.user?.preferences);
	});

	// Display title, model name, and description from either page data or manual store setting
	// List pages take their title from the URL synchronously: $pageTitle is set in a client
	// effect, so relying on it alone renders a blank (or the previous page's) title first.
	const displayTitle = $derived(
		page.data?.title || URL_MODEL_MAP[urlModel() ?? '']?.localNamePlural || $pageTitle
	);

	// Auto-detect model from URL for list pages
	// Match pattern: /model-name or /model-name/ (but not /model-name/uuid or /model-name/something)
	const urlModel = $derived(() => {
		const path = page.url.pathname;
		const match = path.match(/^\/([a-z-]+)\/?$/);
		return match ? match[1] : null;
	});

	// Generate description key from URL model: "risk-matrices" → "riskMatricesDescription"
	const urlDescriptionKey = $derived(() => {
		const model = urlModel();
		if (!model) return null;

		const camelCase = model
			.split('-')
			.map((word, index) => (index === 0 ? word : word.charAt(0).toUpperCase() + word.slice(1)))
			.join('');

		return `${camelCase}Description`;
	});

	// Determine if we're on a list page vs detail page
	// List page: URL matches /model-name pattern (e.g., /risk-assessments)
	// Detail page: has an object title from loadDetail (e.g., /risk-assessments/uuid)
	const matchesListUrl = $derived(!!urlModel());
	const hasObjectTitle = $derived(!!page.data?.title);

	// For list pages: show description subtitle
	// For detail pages: show model name subtitle
	const displayModelName = $derived(
		hasObjectTitle ? page.data?.modelVerboseName || $modelName : ''
	);

	const displayModelDescription = $derived(
		(() => {
			// Only show description on list pages (not on detail pages with object titles)
			if (hasObjectTitle) return '';
			if (!matchesListUrl && !page.data?.modelDescriptionKey) return '';

			// List pages: get description from i18n
			const descKey = page.data?.modelDescriptionKey || urlDescriptionKey();
			if (descKey && m[descKey]) {
				return m[descKey]();
			}

			// Fallback to manual store
			return $modelDescription;
		})()
	);

	run(() => {
		if (browser) {
			const fromLogin = getCookie('from_login');
			if (fromLogin === 'true') {
				deleteCookie('from_login');
				fetch('/fe-api/waiting-risk-acceptances').then(async (res) => {
					const data = await res.json();
					const number = data.count ?? 0;
					if (number <= 0) return;
					clientSideToast.set({
						message: m.waitingRiskAcceptances({
							number,
							s: number > 1 ? 's' : '',
							itPlural: number > 1 ? 'i' : 'e'
						}),
						type: 'info'
					});
				});
			}
		}
	});

	const licenseExpirationNotifyDays = data.LICENSE_EXPIRATION_NOTIFY_DAYS;
	const licenseExpirationMessage = data.LICENSE_EXPIRATION_MESSAGE;
	const licenseStatus: Record<string, any> = data.licenseStatus;

	const licenseAboutToExpire =
		licenseStatus?.status === 'active' &&
		(licenseStatus?.in_grace_period || licenseStatus?.days_left <= licenseExpirationNotifyDays);
	import type { PageData, ActionData } from './$types';
	import { fullScreen, getStartedTrigger } from '#lib/utils/stores.js';

	import { getSidebarVisibleItems } from '#lib/utils/sidebar-config.js';
	import { interceptExternalLinks, setGlobalModalStore } from '#lib/utils/external-links.js';

	const modalStore: ModalStore = getModalStore();

	// Sync the qualification/risk-category wording flag before children render
	// (hydration would otherwise flip labels back), then keep it in sync when
	// settings are invalidated.
	setUseRiskCategoryLabel(data?.settings?.use_risk_category_label);
	$effect.pre(() => {
		setUseRiskCategoryLabel(data?.settings?.use_risk_category_label);
	});

	const clientSettings = $derived(page.data.clientSettings);

	// Initialize external link interceptor
	$effect(() => {
		if (browser) {
			setGlobalModalStore(modalStore);
			interceptExternalLinks();
		}
	});

	$effect(() => {
		if (
			browser &&
			(!data?.featureflags?.focus_mode || data?.user?.is_third_party) &&
			($focusMode.id || getCookie('focus_folder_id'))
		) {
			clearFocusMode();
			refreshAll();
		}
	});

	// The tree is loaded without the focus: a focused domain that is not in it
	// was deleted, or is no longer one this user can reach. The server does not
	// apply such a focus, so the page must not show it either.
	function treeHolds(tree: { uuid: string | null; children?: unknown[] }, id: string) {
		const pending = [tree];
		while (pending.length > 0) {
			const node = pending.pop()!;
			if (node.uuid === id) return true;
			pending.push(...((node.children ?? []) as (typeof tree)[]));
		}
		return false;
	}

	$effect(() => {
		const focused = $focusMode.id || getCookie('focus_folder_id');
		if (browser && focused && data?.orgTree && !treeHolds(data.orgTree, focused)) {
			clearFocusMode();
			refreshAll();
		}
	});
</script>

<svelte:head>
	<title>{clientSettings.settings.name || 'CISO Assistant'} | {safeTranslate(displayTitle)}</title>
</svelte:head>

<!-- App Shell -->
{#if data?.user?.is_third_party}
	<RespondentShell title={safeTranslate(displayTitle)}>
		{@render children?.()}
	</RespondentShell>
{:else}
	<div class="overflow-x-clip {$fullScreen ? '[&>.sidebar]:hidden' : ''}">
		<SideBar bind:open={sidebarOpen} {sideBarVisibleItems} />

		<div
			class={$fullScreen
				? ''
				: `sticky top-0 z-50 transition-all duration-300 ${classesSidebarOpen(sidebarOpen)}`}
		>
			{#if data.licenseStatus.status === 'expired'}
				<aside class="preset-tonal-warning text-center w-full items-center py-2">
					{m.licenseExpiredMessage()}
					{#if licenseExpirationMessage}
						<MarkdownRenderer content={licenseExpirationMessage} class="text-center" />
					{/if}
				</aside>
			{:else if licenseAboutToExpire}
				<aside class="preset-tonal-warning text-center w-full items-center py-2">
					{#if licenseStatus.in_grace_period}
						{m.licenseGracePeriodMessage({
							date: formatDateOrDateTime(licenseStatus.grace_period_end, getLocale()) ?? ''
						})}
					{:else if licenseStatus.days_left === 0}
						{m.licenseExpiresToday()}
					{:else if licenseStatus.days_left === 1}
						{m.licenseExpiresTomorrow()}
					{:else}
						{m.licenseExpiresInDays({ days_left: licenseStatus.days_left })}
					{/if}
					{#if licenseExpirationMessage}
						<MarkdownRenderer content={licenseExpirationMessage} class="text-center" />
					{/if}
				</aside>
			{/if}
			<AppBar
				class="border-b border-surface-200-800 bg-surface-50-950 w-auto {$fullScreen
					? 'hidden!'
					: ''}"
			>
				<div class="flex flex-wrap items-start justify-between gap-2 px-2 md:px-4">
					<!-- Mobile hamburger menu -->
					<button
						id="sidebar-menu-btn"
						aria-label={m.toggleSidebar()}
						aria-expanded={sidebarOpen}
						aria-controls="app-sidebar"
						onclick={() => (sidebarOpen = !sidebarOpen)}
						class="md:hidden mr-1 mt-1 p-1.5 compact:min-h-11 compact:min-w-11 rounded-lg text-surface-600-400 hover:bg-surface-200-800 transition-colors cursor-pointer"
					>
						<i class="fa-solid fa-bars text-lg"></i>
					</button>
					<div class="flex-1 min-w-48">
						<div
							class="text-xl md:text-2xl font-bold pb-1 bg-linear-to-r from-pink-500 to-violet-600 bg-clip-text text-transparent break-words"
							id="page-title"
						>
							{safeTranslate(displayTitle)}
						</div>
						{#if displayModelName}
							<div class="text-sm text-surface-600-400 font-medium">
								{safeTranslate(displayModelName)}
							</div>
						{/if}
						{#if displayModelDescription}
							<div class="text-xs text-surface-500 italic">
								{safeTranslate(displayModelDescription)}
							</div>
						{/if}
					</div>
					<div class="flex flex-wrap items-center gap-2 sm:gap-3">
						<PageHelpButton />
						{#if sideBarVisibleItems.notifications}
							<NotificationBell />
						{/if}
						<div class="hidden sm:block">
							<ThemeToggle />
						</div>
						{#if data?.featureflags?.custom_portals}
							<a
								href="/portal"
								class="flex items-center gap-2 shrink-0 rounded-lg border border-surface-200-800 bg-surface-100-900/80 px-2 py-1 sm:px-3 sm:py-1.5
					text-xs text-surface-600-400 hover:bg-surface-200-800 hover:border-surface-300-700 hover:text-surface-700-300
					transition-all duration-150"
							>
								<i class="fa-solid fa-table-cells-large text-surface-500"></i>
								<span class="hidden sm:inline">{m.portals()}</span>
							</a>
						{/if}
						<button
							onclick={() => commandPalette?.toggle()}
							aria-label={m.search()}
							data-testid="command-palette-trigger"
							class="flex items-center gap-2 shrink-0 rounded-lg border border-surface-200-800 bg-surface-100-900/80 px-3 py-1.5
				text-xs text-surface-600-400 hover:bg-surface-200-800 hover:border-surface-300-700 hover:text-surface-700-300
				transition-all duration-150 cursor-pointer"
						>
							<i class="fa-solid fa-magnifying-glass text-surface-500"></i>
							<span class="hidden sm:inline text-surface-500">{m.searchEllipsis()}</span>
							<Kbd keys={['mod', 'K']} class="max-sm:hidden" />
						</button>
						{#if data?.featureflags?.focus_mode}
							<FocusModeSelector orgTree={data?.orgTree} />
						{/if}
						{#if data?.user?.is_admin && data?.settings?.show_get_started !== false}
							<button
								onclick={() => getStartedTrigger.set(true)}
								class="hidden sm:inline-flex shrink-0 px-2 py-1 sm:px-3 sm:py-1.5 rounded-full bg-violet-500 text-white text-xs font-semibold shadow-lg
				ring-2 ring-violet-400 ring-offset-2 transition-all duration-300 hover:bg-violet-600
				hover:ring-violet-300 hover:ring-offset-violet-100 hover:shadow-violet-500/50
				focus:outline-hidden focus:ring-violet-500 cursor-pointer"
							>
								<i class="fa-solid fa-rocket sm:mr-1"></i>
								<span class="hidden sm:inline">{m.getStarted()}</span>
							</button>
						{/if}
					</div>
				</div>
				<div class="px-2 md:px-4">
					<hr class="my-1" />
					<Breadcrumbs />
				</div>
			</AppBar>
		</div>
		<!-- Router Slot -->
		<CommandPalette bind:this={commandPalette} />
		{#if page.data.featureflags?.chat_mode}
			<div class={$fullScreen ? 'hidden' : 'contents'}>
				<ChatWidget />
			</div>
		{/if}
		<main
			class={$fullScreen
				? ''
				: `min-h-screen p-4 md:p-6 lg:p-8 bg-linear-to-br from-violet-100 to-slate-200 dark:from-surface-900 dark:to-surface-950 transition-all duration-300 ${classesSidebarOpen(sidebarOpen)}`}
		>
			<PageHelp />
			{@render children?.()}
		</main>
		<!-- ---- / ---- -->
	</div>
{/if}
