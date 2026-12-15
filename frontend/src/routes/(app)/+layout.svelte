<script lang="ts">
	import Kbd from '#lib/components/utils/Kbd.svelte';

	// Most of your app wide CSS should be put in this file
	import '../../app.css';

	import { AppBar } from '@skeletonlabs/skeleton-svelte';
	import { safeTranslate, setUseRiskCategoryLabel } from '#lib/utils/i18n.js';
	import { URL_MODEL_MAP } from '#lib/utils/crud.js';

	import SideBar from '#lib/components/SideBar/SideBar.svelte';
	import Breadcrumbs from '#lib/components/Breadcrumbs/Breadcrumbs.svelte';
	import MarkdownRenderer from '#lib/components/MarkdownRenderer.svelte';
	import FocusModeSelector from '#lib/components/FocusMode/FocusModeSelector.svelte';
	import {
		pageTitle,
		modelName,
		modelDescription,
		getStartedTrigger,
		clearFocusMode,
		focusMode
	} from '#lib/utils/stores.js';
	import { getCookie } from '#lib/utils/cookies.js';
	import { browser } from '$app/env';
	import { page } from '$app/state';
	import { refreshAll } from '$app/navigation';
	import { m } from '#paraglide/messages.js';
	import { getLocale } from '#paraglide/runtime.js';
	import { formatDateOrDateTime } from '#lib/utils/datetime.js';
	import { IS_ENTERPRISE } from '#lib/utils/constants.js';

	import type { LayoutData, ActionData } from './$types';
	import { getSidebarVisibleItems } from '#lib/utils/sidebar-config.js';
	import { getModalStore, type ModalStore } from '#lib/components/Modals/stores.js';

	import CommandPalette from '#lib/components/CommandPalette/CommandPalette.svelte';
	import ThemeToggle from '#lib/components/ThemeToggle/ThemeToggle.svelte';
	import NotificationBell from '#lib/components/NotificationBell/NotificationBell.svelte';
	import ChatWidget from '#lib/components/ChatWidget/ChatWidget.svelte';
	import RespondentShell from '#lib/components/RespondentShell/RespondentShell.svelte';
	import {
		interceptExternalLinks,
		setGlobalModalStore,
		setShowWarningExternalLinks
	} from '#lib/utils/external-links.js';
	import { onMount } from 'svelte';
	import { initThemeFromUser } from '#lib/utils/theme.js';

	let commandPalette: ReturnType<typeof CommandPalette> | undefined = $state();

	let sidebarOpen = $state(true);

	let classesSidebarOpen = $derived((open: boolean) => (open ? 'ml-64' : 'ml-7'));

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

	const modalStore: ModalStore = getModalStore();

	// Sync the qualification/risk-category wording flag before children render
	// (hydration would otherwise flip labels back), then keep it in sync when
	// settings are invalidated.
	setUseRiskCategoryLabel(data?.settings?.use_risk_category_label);
	$effect.pre(() => {
		setUseRiskCategoryLabel(data?.settings?.use_risk_category_label);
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
			// Exception: pages that explicitly provide a modelDescriptionKey
			if (hasObjectTitle && !page.data?.modelDescriptionKey) return '';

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

	// The client name (enterprise edition) replaces "CISO Assistant" in the browser tab title.
	const clientSettings = $derived(page.data.clientSettings);

	// License expiration banner (enterprise edition only).
	const licenseStatus: Record<string, any> = $derived(data.licenseStatus);
	const licenseAboutToExpire = $derived(
		licenseStatus?.status === 'active' &&
			(licenseStatus?.in_grace_period ||
				licenseStatus?.days_left <= data.LICENSE_EXPIRATION_NOTIFY_DAYS)
	);

	// Initialize external link interceptor
	$effect(() => {
		if (browser) {
			setGlobalModalStore(modalStore);
			// Set the warning preference from settings (default to true if not set)
			const showWarning = data?.settings?.show_warning_external_links ?? true;
			setShowWarningExternalLinks(showWarning);
			interceptExternalLinks();
		}
	});

	// Focus mode is an enterprise edition feature, unavailable to third-party respondents.
	// Requests keep carrying a leftover focus (persisted store or cookie), so clear it when
	// focus mode is unavailable.
	$effect(() => {
		const focusModeAvailable =
			IS_ENTERPRISE && data?.featureflags?.focus_mode && !data?.user?.is_third_party;
		if (browser && !focusModeAvailable && ($focusMode.id || getCookie('focus_folder_id'))) {
			clearFocusMode();
			refreshAll();
		}
	});

	// Apply the theme persisted in the user's server-side preferences (ui.theme).
	// Falls back to localStorage / system preference when no server value is set.
	onMount(() => {
		initThemeFromUser(data.user?.preferences);
	});

	// $inspect(data);
</script>

<svelte:head>
	<title
		>{(IS_ENTERPRISE && clientSettings?.settings?.name) || 'CISO Assistant'} | {safeTranslate(
			displayTitle
		)}</title
	>
</svelte:head>

<!-- App Shell -->
<!-- min-height and background live here (not on <main>) so appbar + main can
     add up to exactly one viewport; min-h-screen on <main> alone always overflowed. -->

{#if data?.user?.is_third_party}
	<RespondentShell title={safeTranslate(displayTitle)}>
		{@render children?.()}
	</RespondentShell>
{:else}
	<div
		class="overflow-x-clip min-h-dvh bg-linear-to-br from-violet-100 to-slate-200 dark:from-surface-900 dark:to-surface-950"
	>
		<SideBar bind:open={sidebarOpen} {sideBarVisibleItems} />

		<!-- Sticky wrapper so the license banner stays on top of the app bar. -->
		<div class="sticky top-0 z-50 transition-all duration-300 {classesSidebarOpen(sidebarOpen)}">
			{#if IS_ENTERPRISE}
				{#if licenseStatus?.status === 'expired'}
					<aside class="preset-tonal-warning text-center w-full items-center py-2">
						{m.licenseExpiredMessage()}
						{#if data.LICENSE_EXPIRATION_MESSAGE}
							<MarkdownRenderer content={data.LICENSE_EXPIRATION_MESSAGE} class="text-center" />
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
						{#if data.LICENSE_EXPIRATION_MESSAGE}
							<MarkdownRenderer content={data.LICENSE_EXPIRATION_MESSAGE} class="text-center" />
						{/if}
					</aside>
				{/if}
			{/if}
			<AppBar class="border-b border-surface-200-800 bg-surface-50-950 w-auto pb-2 px-4">
				<div class="flex items-start justify-between px-4">
					<div>
						<div
							class="text-2xl font-bold pb-1 bg-linear-to-r from-pink-500 to-violet-600 bg-clip-text text-transparent"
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
					<div class="flex items-center gap-2">
						{#if sideBarVisibleItems.notifications}
							<NotificationBell />
						{/if}
						<ThemeToggle />
						{#if data?.featureflags?.custom_portals}
							<a
								href="/portal"
								class="flex items-center gap-2 shrink-0 rounded-lg border border-surface-200-800 bg-surface-100-900/80 px-3 py-1.5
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
							<Kbd keys={['mod', 'K']} class="hidden sm:inline-flex" />
						</button>
						{#if IS_ENTERPRISE && data?.featureflags?.focus_mode}
							<FocusModeSelector orgTree={data?.orgTree} />
						{/if}
						{#if data?.user?.is_admin && data?.settings?.show_get_started !== false}
							<button
								onclick={() => getStartedTrigger.set(true)}
								class="shrink-0 px-3 py-1.5 rounded-full bg-violet-500 dark:bg-violet-600 text-white text-xs font-semibold shadow-lg
				ring-2 ring-violet-400 ring-offset-2 transition-all duration-300 hover:bg-violet-600
				hover:ring-violet-300 hover:ring-offset-violet-100 hover:shadow-violet-500/50
				focus:outline-hidden focus:ring-violet-500 cursor-pointer"
							>
								<i class="fa-solid fa-rocket mr-1"></i>
								{m.getStarted()}
							</button>
						{/if}
					</div>
				</div>
				<div class="px-4">
					<hr class="my-1" />
					<Breadcrumbs />
				</div>
			</AppBar>
		</div>
		<!-- Router Slot -->
		<CommandPalette bind:this={commandPalette} />
		{#if page.data.featureflags?.chat_mode}
			<ChatWidget />
		{/if}
		<main class="p-8 transition-all duration-300 {classesSidebarOpen(sidebarOpen)}">
			{@render children?.()}
		</main>
		<!-- ---- / ---- -->
	</div>
{/if}
