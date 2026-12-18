<script lang="ts">
	import { navigating, page } from '$app/state';
	import { goto, preloadData } from '$app/navigation';
	import { m } from '#paraglide/messages.js';
	import { Tabs } from '@skeletonlabs/skeleton-svelte';
	import AuditLogForwardingSettings from '#enterprise/lib/components/Settings/AuditLogForwardingSettings.svelte';
	import EmailTemplatesSettings from '#enterprise/lib/components/Settings/EmailTemplatesSettings.svelte';
	import WordTemplatesSettings from '#enterprise/lib/components/Settings/WordTemplatesSettings.svelte';
	import DocHtmlTemplatesSettings from '#enterprise/lib/components/Settings/DocHtmlTemplatesSettings.svelte';
	import ClientSettings from '#enterprise/routes/(app)/(internal)/settings/client-settings/+page.svelte';
	import InfraConfig from '#enterprise/routes/(app)/(internal)/settings/infra-config/+page.svelte';

	interface Props {
		data: Record<string, any>;
		/** The active tab. */
		group: string;
	}

	let { data, group }: Props = $props();

	const SUB_PAGE_TABS: Record<string, string> = {
		clientSettings: '/settings/client-settings',
		infraConfig: '/settings/infra-config'
	};

	let subPageData = $state.raw<Record<string, any>>({});

	async function loadSubPage(tab: string) {
		const href = SUB_PAGE_TABS[tab];
		if (!href || subPageData[tab]) return;
		const result = await preloadData(href);
		if (result.type === 'loaded' && result.status === 200) {
			subPageData = { ...subPageData, [tab]: result.data };
		} else if (group === tab && !navigating.to) {
			// Fall back to opening the sub-page itself.
			goto(href);
		}
	}

	// Runs on open too: a deep link (`/settings?tab=clientSettings`) can start on a sub-page tab.
	$effect(() => {
		loadSubPage(group);
	});
</script>

<Tabs.Content value="auditLogForwarding"><AuditLogForwardingSettings {data} /></Tabs.Content>
<Tabs.Content value="emailTemplates">
	<div class="space-y-8">
		<section>
			<h3 class="h4 font-semibold mb-4">
				<i class="fa-solid fa-file-lines mr-2"></i>{m.reportTemplates()}
			</h3>
			<WordTemplatesSettings />
		</section>
		<hr />
		<section>
			<h3 class="h4 font-semibold mb-4">
				<i class="fa-solid fa-file-pdf mr-2"></i>{m.docHtmlTemplates()}
			</h3>
			<DocHtmlTemplatesSettings />
		</section>
		<hr />
		<section>
			<h3 class="h4 font-semibold mb-4">
				<i class="fa-solid fa-envelope mr-2"></i>{m.emailTemplates()}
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
						<div class="card p-4 bg-inherit flex flex-col space-y-3">
							<a class="unstyled" href="/settings/integrations/jira">
								<div class="flex flex-col space-y-2 hover:bg-primary-50-950 card p-4">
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
						<div class="card p-4 bg-inherit flex flex-col space-y-3">
							<a class="unstyled" href="/settings/integrations/servicenow">
								<div class="flex flex-col space-y-2 hover:bg-primary-50-950 card p-4">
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
						<div class="card p-4 bg-inherit flex flex-col space-y-3">
							<a class="unstyled" href="/settings/integrations/glpi">
								<div class="flex flex-col space-y-2 hover:bg-primary-50-950 card p-4">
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
<Tabs.Content value="clientSettings" class="p-4">
	{#if subPageData.clientSettings}
		<ClientSettings data={subPageData.clientSettings} />
	{:else}
		<p>{m.loading()}...</p>
	{/if}
</Tabs.Content>
{#if page.data?.featureflags?.infra_config_management}
	<Tabs.Content value="infraConfig" class="p-4">
		{#if subPageData.infraConfig}
			<InfraConfig data={subPageData.infraConfig} />
		{:else}
			<p>{m.loading()}...</p>
		{/if}
	</Tabs.Content>
{/if}
