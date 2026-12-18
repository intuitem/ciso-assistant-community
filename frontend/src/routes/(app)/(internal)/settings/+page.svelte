<script lang="ts">
	import { page } from '$app/state';
	import { m } from '#paraglide/messages.js';
	import { Tabs } from '@skeletonlabs/skeleton-svelte';
	import GeneralSettings from '#lib/components/Settings/GeneralSettings.svelte';
	import SSOSettings from '#lib/components/Settings/SSOSettings.svelte';
	import SCIMSettings from '#lib/components/Settings/SCIMSettings.svelte';
	import FeatureFlagsSettings from '#lib/components/Settings/FeatureFlagsSettings.svelte';
	import NotificationChannelsSettings from '#lib/components/Settings/NotificationChannelsSettings.svelte';
	import WebhooksSettings from '#lib/components/Settings/WebhooksSettings.svelte';
	import VulnerabilitySlaSettings from '#lib/components/Settings/VulnerabilitySlaSettings.svelte';
	import SecIntelFeedsSettings from '#lib/components/Settings/SecIntelFeedsSettings.svelte';
	import MailerSettings from '#lib/components/Settings/MailerSettings.svelte';
	import EnterpriseSettingsTabs from '#enterprise/lib/components/Settings/EnterpriseSettingsTabs.svelte';
	import EnterpriseSettingsPanels from '#enterprise/lib/components/Settings/EnterpriseSettingsPanels.svelte';
	import { IS_ENTERPRISE } from '#lib/utils/constants.js';

	let group = $state(page.url.searchParams.get('tab') || 'general');

	let { data } = $props();
</script>

<Tabs
	value={group}
	onValueChange={(e) => {
		group = e.value;
	}}
>
	<Tabs.List class="flex-nowrap overflow-x-auto gap-2">
		<Tabs.Trigger value="general"><i class="fa-solid fa-globe"></i> {m.general()}</Tabs.Trigger>
		<Tabs.Trigger value="sso"><i class="fa-solid fa-key"></i> {m.sso()}</Tabs.Trigger>
		{#if IS_ENTERPRISE && page.data?.featureflags?.idp_groups}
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
		{#if page.data?.featureflags?.vulnerability_sla}
			<Tabs.Trigger value="vulnerabilitySla"
				><i class="fa-solid fa-bug"></i> {m.vulnerabilitySlaPolicy()}</Tabs.Trigger
			>
		{/if}
		<Tabs.Trigger value="secIntelFeeds"
			><i class="fa-solid fa-satellite-dish"></i> {m.secIntelFeeds()}</Tabs.Trigger
		>
		{#if data.mailerSettings}
			<Tabs.Trigger value="mailer"><i class="fa-solid fa-envelope"></i> {m.mailer()}</Tabs.Trigger>
		{/if}
		{#if page.data?.featureflags?.outgoing_webhooks}
			<Tabs.Trigger value="webhooks"
				><span class="flex flex-row gap-2 items-center ml-0"
					><svg
						class="text-surface-950-50"
						width="20px"
						height="20px"
						viewBox="0 0 24 24"
						xmlns="http://www.w3.org/2000/svg"
					>
						<title>webhook</title>
						<rect width="24" height="24" fill="none" />
						<path
							class="fill-current"
							d="M10.46,19a4.59,4.59,0,0,1-6.37,1.15,4.63,4.63,0,0,1,2.49-8.38l0,1.43a3.17,3.17,0,0,0-2.36,1.36A3.13,3.13,0,0,0,5,18.91a3.11,3.11,0,0,0,4.31-.84,3.33,3.33,0,0,0,.56-1.44v-1l5.58,0,.07-.11a1.88,1.88,0,1,1,.67,2.59,1.77,1.77,0,0,1-.83-1l-4.07,0A5,5,0,0,1,10.46,19m7.28-7.14a4.55,4.55,0,1,1-1.12,9,4.63,4.63,0,0,1-3.43-2.21L14.43,18a3.22,3.22,0,0,0,2.32,1.45,3.05,3.05,0,1,0,.75-6.06,3.39,3.39,0,0,0-1.53.18l-.85.44L12.54,9.2h-.22a1.88,1.88,0,1,1,.13-3.76A1.93,1.93,0,0,1,14.3,7.39a1.88,1.88,0,0,1-.46,1.15l1.9,3.51a4.75,4.75,0,0,1,2-.19M8.25,9.14A4.54,4.54,0,1,1,16.62,5.6a4.61,4.61,0,0,1-.2,4.07L15.18,9a3.17,3.17,0,0,0,.09-2.73A3.05,3.05,0,1,0,9.65,8.6,3.21,3.21,0,0,0,11,10.11l.39.21-3.07,5a1.09,1.09,0,0,1,.1.19,1.88,1.88,0,1,1-2.56-.83,1.77,1.77,0,0,1,1.23-.17l2.31-3.77A4.41,4.41,0,0,1,8.25,9.14Z"
						/>
					</svg>
					{m.webhooks()}</span
				></Tabs.Trigger
			>
		{/if}
		<EnterpriseSettingsTabs />
		<Tabs.Indicator />
	</Tabs.List>
	<Tabs.Content value="general"><GeneralSettings {data} /></Tabs.Content>
	<Tabs.Content value="sso"><SSOSettings {data} /></Tabs.Content>
	{#if IS_ENTERPRISE && page.data?.featureflags?.idp_groups}
		<Tabs.Content value="scim"><SCIMSettings {data} /></Tabs.Content>
	{/if}
	<Tabs.Content value="featureFlags"><FeatureFlagsSettings {data} /></Tabs.Content>
	{#if page.data?.featureflags?.notification_center}
		<Tabs.Content value="notificationChannels"><NotificationChannelsSettings /></Tabs.Content>
	{/if}
	{#if page.data?.featureflags?.vulnerability_sla}
		<Tabs.Content value="vulnerabilitySla"><VulnerabilitySlaSettings {data} /></Tabs.Content>
	{/if}
	<Tabs.Content value="secIntelFeeds"><SecIntelFeedsSettings {data} /></Tabs.Content>
	{#if data.mailerSettings}
		<Tabs.Content value="mailer"><MailerSettings {data} /></Tabs.Content>
	{/if}
	<Tabs.Content value="webhooks"
		><WebhooksSettings {data} allowMultiple={IS_ENTERPRISE} /></Tabs.Content
	>
	<EnterpriseSettingsPanels {data} {group} />
</Tabs>
