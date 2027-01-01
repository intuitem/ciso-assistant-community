<script lang="ts">
	import { navigating, page } from '$app/state';
	import * as m from '#paraglide/messages.js';
	import { Tabs } from '@skeletonlabs/skeleton-svelte';
	import ClientSettings from './client-settings/+page.svelte';
	import InfraConfig from './infra-config/+page.svelte';
	import { goto, preloadData } from '$app/navigation';
	import { browser } from '$app/env';
	import GeneralSettings from '#lib/components/Settings/GeneralSettings.svelte';
	import SSOSettings from '#lib/components/Settings/SSOSettings.svelte';
	import SCIMSettings from '#lib/components/Settings/SCIMSettings.svelte';
	import FeatureFlagsSettings from '#lib/components/Settings/FeatureFlagsSettings.svelte';
	import NotificationChannelsSettings from '#lib/components/Settings/NotificationChannelsSettings.svelte';
	import WebhooksSettings from '#lib/components/Settings/WebhooksSettings.svelte';
	import VulnerabilitySlaSettings from '#lib/components/Settings/VulnerabilitySlaSettings.svelte';
	import SecIntelFeedsSettings from '#lib/components/Settings/SecIntelFeedsSettings.svelte';
	import EmailTemplatesSettings from '#lib/components/Settings/EmailTemplatesSettings.svelte';
	import WordTemplatesSettings from '#lib/components/Settings/WordTemplatesSettings.svelte';
	import DocHtmlTemplatesSettings from '#lib/components/Settings/DocHtmlTemplatesSettings.svelte';
	import AuditLogForwardingSettings from '#lib/components/Settings/AuditLogForwardingSettings.svelte';
	import MailerSettings from '#lib/components/Settings/MailerSettings.svelte';

	// Tabs whose content lives in a dedicated sub-route and is preloaded into
	// page.state instead of being loaded by the main settings page.
	const PRELOAD_TABS: Record<string, { href: string; stateKey: string }> = {
		clientSettings: { href: '/settings/client-settings', stateKey: 'clientSettings' },
		infraConfig: { href: '/settings/infra-config', stateKey: 'infraConfig' }
	};

	// page.state (shallow routing) is dropped by server form-action POSTs, which
	// would otherwise snap the active tab back to "general". sessionStorage keeps
	// the selection across those round-trips.
	const SETTINGS_TAB_STORAGE_KEY = 'settingsActiveTab';

	// Tabs that only exist when their feature flag is enabled. A persisted or
	// stale tab is restored only when it is actually available, so the settings
	// page never initialises on a hidden tab (e.g. `scim` with idp_groups off).
	const FLAG_GATED_TABS: Record<string, string> = {
		scim: 'idp_groups',
		notificationChannels: 'notification_center',
		webhooks: 'outgoing_webhooks',
		auditLogForwarding: 'audit_log_forwarding',
		infraConfig: 'infra_config_management'
	};
	const KNOWN_TABS = new Set([
		'general',
		'sso',
		'scim',
		'featureFlags',
		'notificationChannels',
		'vulnerabilitySla',
		'secIntelFeeds',
		'mailer',
		'webhooks',
		'auditLogForwarding',
		'emailTemplates',
		'integrations',
		'clientSettings',
		'infraConfig'
	]);

	function tabAvailable(tab: string | null | undefined): tab is string {
		if (!tab || !KNOWN_TABS.has(tab)) return false;
		// Loaded only when the backend runs with ENABLE_CUSTOM_MAILER and the
		// user may view it (see the community +page.server.ts).
		if (tab === 'mailer') return Boolean(page.data?.mailerSettings);
		const flag = FLAG_GATED_TABS[tab];
		return flag ? Boolean(page.data?.featureflags?.[flag]) : true;
	}

	function deriveInitialTab(): string {
		if (tabAvailable(page.state?.settingsTab)) return page.state.settingsTab;
		for (const [tab, { href }] of Object.entries(PRELOAD_TABS)) {
			if (page.url.pathname.endsWith(href.replace('/settings', ''))) return tab;
		}
		// A deep link (/settings?tab=featureFlags) names its tab, so it beats the
		// remembered one. Tabs backed by a sub-route have their own URL instead.
		const linked = page.url.searchParams.get('tab');
		if (tabAvailable(linked) && !PRELOAD_TABS[linked]) return linked;
		if (browser) {
			const saved = sessionStorage.getItem(SETTINGS_TAB_STORAGE_KEY);
			if (tabAvailable(saved)) {
				const preload = PRELOAD_TABS[saved];
				if (!preload || page.state?.[preload.stateKey]) return saved;
			}
		}
		return 'general';
	}

	// Use string-based state for the active tab for better readability and maintenance.
	let group = $state(deriveInitialTab());

	$effect(() => {
		const nextTab = deriveInitialTab();
		if (group !== nextTab) {
			group = nextTab;
		}
	});

	let { data } = $props();

	// Centralized handler for tab changes.
	async function handleTabChange(newValue: string) {
		group = newValue;
		if (browser) sessionStorage.setItem(SETTINGS_TAB_STORAGE_KEY, newValue);
		const nextState = { ...page.state, settingsTab: newValue };

		// Tabs backed by a sub-route preload their data into page.state instead of
		// being loaded by the main settings page. We skip the fetch if data already
		// exists to prevent redundant network requests.
		const preload = PRELOAD_TABS[newValue];
		if (preload && !page.state[preload.stateKey]) {
			const result = await preloadData(preload.href);
			// A shallow goto would cancel a navigation the user started meanwhile
			if (navigating.to) return;

			if (result.type === 'loaded' && result.status === 200) {
				// Shallow goto updates page.state without a full navigation.
				// This keeps the UI fast and responsive.
				goto(preload.href, {
					shallow: true,
					state: { ...nextState, [preload.stateKey]: result.data }
				});
			} else {
				// Fallback to a full navigation if preloading fails for any reason.
				goto(preload.href, { state: nextState });
			}
			return;
		}

		if (page.url.pathname !== '/settings') {
			goto('/settings', { state: nextState });
		} else {
			goto('/settings', { shallow: true, state: nextState });
		}
	}
</script>

<Tabs value={group} onValueChange={(e) => handleTabChange(e.value)}>
	<Tabs.List class="flex-nowrap overflow-x-auto gap-2">
		<Tabs.Trigger value="general"><i class="fa-solid fa-globe"></i> {m.general()}</Tabs.Trigger>
		<Tabs.Trigger value="sso"><i class="fa-solid fa-key"></i> {m.sso()}</Tabs.Trigger>
		{#if page.data?.featureflags?.idp_groups}
			<Tabs.Trigger value="scim"><i class="fa-solid fa-arrows-rotate"></i> {m.scim()}</Tabs.Trigger>
		{/if}
		<Tabs.Trigger value="featureFlags"
			><i class="fa-solid fa-flag"></i> {m.featureFlags()}</Tabs.Trigger
		>
		{#if page.data?.featureflags?.notification_center}
			<Tabs.Trigger value="notificationChannels"
				><i class="fa-solid fa-bell"></i> {m.notifications()}</Tabs.Trigger
			>
		{/if}
		<Tabs.Trigger value="vulnerabilitySla"
			><i class="fa-solid fa-bug"></i> {m.vulnerabilitySlaPolicy()}</Tabs.Trigger
		>
		<Tabs.Trigger value="secIntelFeeds"
			><i class="fa-solid fa-satellite-dish"></i> {m.secIntelFeeds()}</Tabs.Trigger
		>
		{#if data.mailerSettings}
			<Tabs.Trigger value="mailer"><i class="fa-solid fa-envelope"></i> {m.mailer()}</Tabs.Trigger>
		{/if}
		{#if page.data?.featureflags?.outgoing_webhooks}
			<Tabs.Trigger value="webhooks"
				><span class="flex flex-row gap-1 items-center"
					><svg
						width="16"
						height="16"
						viewBox="0 0 24 24"
						xmlns="http://www.w3.org/2000/svg"
						fill="currentColor"
					>
						<title>webhook</title>
						<rect width="24" height="24" fill="none"></rect>
						<path
							d="M10.46,19a4.59,4.59,0,0,1-6.37,1.15,4.63,4.63,0,0,1,2.49-8.38l0,1.43a3.17,3.17,0,0,0-2.36,1.36A3.13,3.13,0,0,0,5,18.91a3.11,3.11,0,0,0,4.31-.84,3.33,3.33,0,0,0,.56-1.44v-1l5.58,0,.07-.11a1.88,1.88,0,1,1,.67,2.59,1.77,1.77,0,0,1-.83-1l-4.07,0A5,5,0,0,1,10.46,19m7.28-7.14a4.55,4.55,0,1,1-1.12,9,4.63,4.63,0,0,1-3.43-2.21L14.43,18a3.22,3.22,0,0,0,2.32,1.45,3.05,3.05,0,1,0,.75-6.06,3.39,3.39,0,0,0-1.53.18l-.85.44L12.54,9.2h-.22a1.88,1.88,0,1,1,.13-3.76A1.93,1.93,0,0,1,14.3,7.39a1.88,1.88,0,0,1-.46,1.15l1.9,3.51a4.75,4.75,0,0,1,2-.19M8.25,9.14A4.54,4.54,0,1,1,16.62,5.6a4.61,4.61,0,0,1-.2,4.07L15.18,9a3.17,3.17,0,0,0,.09-2.73A3.05,3.05,0,1,0,9.65,8.6,3.21,3.21,0,0,0,11,10.11l.39.21-3.07,5a1.09,1.09,0,0,1,.1.19,1.88,1.88,0,1,1-2.56-.83,1.77,1.77,0,0,1,1.23-.17l2.31-3.77A4.41,4.41,0,0,1,8.25,9.14Z"
						></path>
					</svg>
					{m.webhooks()}</span
				></Tabs.Trigger
			>
		{/if}
		{#if page.data?.featureflags?.audit_log_forwarding}
			<Tabs.Trigger value="auditLogForwarding"
				><i class="fa-solid fa-shield-halved"></i> {m.auditLogForwarding()}</Tabs.Trigger
			>
		{/if}
		<Tabs.Trigger value="emailTemplates"
			><i class="fa-solid fa-file-lines"></i> {m.templates()}</Tabs.Trigger
		>
		<Tabs.Trigger value="integrations"
			><i class="fa-solid fa-plug"></i> {m.integrations()}</Tabs.Trigger
		>
		<Tabs.Trigger value="clientSettings"
			><i class="fa-solid fa-palette"></i> {m.clientSettings()}</Tabs.Trigger
		>
		{#if page.data?.featureflags?.infra_config_management}
			<Tabs.Trigger value="infraConfig"
				><i class="fa-solid fa-network-wired"></i> {m.infraConfig()}</Tabs.Trigger
			>
		{/if}
		<Tabs.Indicator />
	</Tabs.List>

	<Tabs.Content value="general"><GeneralSettings {data} /></Tabs.Content>
	<Tabs.Content value="sso"><SSOSettings {data} /></Tabs.Content>

	{#if page.data?.featureflags?.idp_groups}
		<Tabs.Content value="scim"><SCIMSettings {data} /></Tabs.Content>
	{/if}

	<Tabs.Content value="featureFlags"><FeatureFlagsSettings {data} /></Tabs.Content>

	{#if page.data?.featureflags?.notification_center}
		<Tabs.Content value="notificationChannels">
			<NotificationChannelsSettings />
		</Tabs.Content>
	{/if}

	<Tabs.Content value="vulnerabilitySla"><VulnerabilitySlaSettings {data} /></Tabs.Content>
	<Tabs.Content value="secIntelFeeds"><SecIntelFeedsSettings {data} /></Tabs.Content>

	{#if data.mailerSettings}
		<Tabs.Content value="mailer"><MailerSettings {data} /></Tabs.Content>
	{/if}

	<Tabs.Content value="webhooks"><WebhooksSettings {data} allowMultiple /></Tabs.Content>
	<Tabs.Content value="auditLogForwarding"><AuditLogForwardingSettings {data} /></Tabs.Content>

	<Tabs.Content value="emailTemplates">
		<div class="space-y-8">
			<section>
				<h3 class="text-base font-semibold flex items-center gap-2 mb-4">
					<i class="fa-solid fa-file-lines text-sm text-primary-500"></i>{m.reportTemplates()}
				</h3>
				<WordTemplatesSettings />
			</section>
			<hr />
			<section>
				<h3 class="text-base font-semibold flex items-center gap-2 mb-4">
					<i class="fa-solid fa-file-pdf text-sm text-primary-500"></i>{m.docHtmlTemplates()}
				</h3>
				<DocHtmlTemplatesSettings />
			</section>
			<hr />
			<section>
				<h3 class="text-base font-semibold flex items-center gap-2 mb-4">
					<i class="fa-solid fa-envelope text-sm text-primary-500"></i>{m.emailTemplates()}
				</h3>
				<EmailTemplatesSettings />
			</section>
		</div>
	</Tabs.Content>
	<Tabs.Content value="integrations">
		<div>
			<span class="text-surface-600-400">{m.configureIntegrations()}</span>
			<div class="flow-root">
				<dl class="divide-y divide-surface-100-900 text-sm">
					<div class="grid grid-cols-1 gap-1 py-3 sm:grid-cols-3 sm:gap-4">
						<dt class="font-medium">{m.itsm()}</dt>
						<dd class="text-surface-900-100 sm:col-span-2">
							<div class="mb-3">
								<a class="unstyled" href="/settings/integrations/jira">
									<div
										class="flex flex-col space-y-2 hover:bg-primary-50-950 card border border-surface-200-800 p-4"
									>
										<span class="flex flex-row justify-between text-xl">
											<i class="text-blue-700 dark:text-blue-300 fab fa-jira"></i>
											{#if page.data.settings?.enabled_integrations?.some((integration: Record<string, any>) => integration.name === 'jira' && integration.configurations?.length)}
												<i class="fa-solid fa-circle-check text-success-600-400"></i>
											{/if}
										</span>
										<span class="flex flex-row space-x-2">
											<h6 class="h6 text-typo-base-light">{m.jira()}</h6>
										</span>
									</div>
								</a>
							</div>
							<div class="mb-3">
								<a class="unstyled" href="/settings/integrations/servicenow">
									<div
										class="flex flex-col space-y-2 hover:bg-primary-50-950 card border border-surface-200-800 p-4"
									>
										<span class="flex flex-row justify-between text-xl">
											<i class="text-green-700 dark:text-green-300 fa-solid fa-o"></i>
											{#if page.data.settings?.enabled_integrations?.some((integration: Record<string, any>) => integration.name === 'servicenow' && integration.configurations?.length)}
												<i class="fa-solid fa-circle-check text-success-600-400"></i>
											{/if}
										</span>
										<span class="flex flex-row space-x-2">
											<h6 class="h6 text-typo-base-light">{m.servicenow()}</h6>
										</span>
									</div>
								</a>
							</div>
							<div class="mb-3">
								<a class="unstyled" href="/settings/integrations/glpi">
									<div
										class="flex flex-col space-y-2 hover:bg-primary-50-950 card border border-surface-200-800 p-4"
									>
										<span class="flex flex-row justify-between text-xl">
											<i class="text-indigo-700 dark:text-indigo-300 fa-solid fa-ticket"></i>
											{#if page.data.settings?.enabled_integrations?.some((integration: Record<string, any>) => integration.name === 'glpi' && integration.configurations?.length)}
												<i class="fa-solid fa-circle-check text-success-600-400"></i>
											{/if}
										</span>
										<span class="flex flex-row space-x-2">
											<h6 class="h6 text-typo-base-light">{m.glpi()}</h6>
										</span>
									</div>
								</a>
							</div>

							<hr />
						</dd>
					</div>
				</dl>
			</div>
		</div>
	</Tabs.Content>
	<Tabs.Content value="clientSettings">
		{#if page.state.clientSettings}
			<ClientSettings data={page.state.clientSettings} />
		{:else}
			<p>{m.loading()}</p>
		{/if}
	</Tabs.Content>
	{#if page.data?.featureflags?.infra_config_management}
		<Tabs.Content value="infraConfig">
			{#if page.state.infraConfig}
				<InfraConfig data={page.state.infraConfig} />
			{:else}
				<p>{m.loading()}</p>
			{/if}
		</Tabs.Content>
	{/if}
</Tabs>
