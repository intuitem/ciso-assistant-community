<script lang="ts">
	import { page } from '$app/state';
	import { m } from '#paraglide/messages.js';
	import { Tabs } from '@skeletonlabs/skeleton-svelte';
</script>

{#if page.data?.featureflags?.audit_log_forwarding}
	<Tabs.Trigger value="auditLogForwarding"
		><i class="fa-solid fa-shield-halved"></i> {m.auditLogForwarding()}</Tabs.Trigger
	>
{/if}
<Tabs.Trigger value="emailTemplates"
	><i class="fa-solid fa-file-lines"></i> {m.templates()}</Tabs.Trigger
>
<Tabs.Trigger value="integrations"><i class="fa-solid fa-plug"></i> {m.integrations()}</Tabs.Trigger
>
<Tabs.Trigger value="clientSettings"
	><i class="fa-solid fa-key"></i> {m.clientSettings()}</Tabs.Trigger
>
{#if page.data?.featureflags?.infra_config_management}
	<Tabs.Trigger value="infraConfig"
		><i class="fa-solid fa-network-wired"></i> {m.infraConfig()}</Tabs.Trigger
	>
{/if}
