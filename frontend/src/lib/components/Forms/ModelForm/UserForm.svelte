<script lang="ts">
	import AutocompleteSelect from '../AutocompleteSelect.svelte';
	import TextField from '#lib/components/Forms/TextField.svelte';
	import MarkdownField from '#lib/components/Forms/MarkdownField.svelte';
	import type { SuperValidated } from 'sveltekit-superforms';
	import type { ModelInfo, CacheLock } from '#lib/utils/types.js';
	import { m } from '#paraglide/messages.js';
	import Checkbox from '#lib/components/Forms/Checkbox.svelte';
	import Select from '#lib/components/Forms/Select.svelte';
	import { languageOptions } from '#lib/utils/locales.js';
	import { page } from '$app/state';
	interface Props {
		form: SuperValidated<any>;
		model: ModelInfo;
		cacheLocks?: Record<string, CacheLock>;
		formDataCache?: Record<string, any>;
		shape?: any;
		context: string;
	}

	let {
		form,
		model,
		cacheLocks = {},
		formDataCache = $bindable({}),
		shape = {},
		context
	}: Props = $props();

	const languageChoices = $derived(languageOptions(model.selectOptions?.['language']));
	// A third party holds rights through respondent groups only
	// (UserWriteSerializer._enforce_third_party_rules).
	const isThirdParty = $derived(Boolean(page.data.object?.is_third_party));
</script>

<TextField
	{form}
	field="email"
	label={m.email()}
	cacheLock={cacheLocks['email']}
	bind:cachedValue={formDataCache['email']}
	data-focusindex="2"
/>
{#if shape.first_name && shape.last_name}
	<TextField
		{form}
		field="first_name"
		label={m.firstName()}
		cacheLock={cacheLocks['first_name']}
		bind:cachedValue={formDataCache['first_name']}
	/>
	<TextField
		{form}
		field="last_name"
		label={m.lastName()}
		cacheLock={cacheLocks['last_name']}
		bind:cachedValue={formDataCache['last_name']}
	/>
{/if}
{#if shape.user_groups}
	<AutocompleteSelect
		{form}
		multiple
		optionsEndpoint="user-groups"
		optionsDetailedUrlParameters={isThirdParty ? [['name', 'BI-UG-TPR']] : []}
		lazy
		field="user_groups"
		pathField="path"
		cacheLock={cacheLocks['user_groups']}
		bind:cachedValue={formDataCache['user_groups']}
		label={m.userGroups()}
		helpText={isThirdParty ? m.thirdPartyUserGroupsHelpText() : undefined}
	/>
{/if}
{#if shape.is_active}
	<Checkbox {form} field="is_active" label={m.isActive()} helpText={m.isActiveHelpText()} />
{/if}
<Select
	{form}
	field="language"
	blank
	options={languageChoices}
	label={m.language()}
	helpText={m.userLanguageHelpText()}
	cacheLock={cacheLocks['language']}
	bind:cachedValue={formDataCache['language']}
/>

{#if context !== 'create'}
	<Checkbox
		{form}
		field="keep_local_login"
		label={m.keepLocalLogin()}
		helpText={m.keepLocalLoginHelpText()}
	/>
{/if}
{#if page.data.user?.is_admin}
	<Checkbox
		{form}
		field="can_connect_apps"
		label={m.canConnectApps()}
		helpText={m.canConnectAppsHelpText()}
	/>
	<!-- third parties cannot create tokens whatever the flag says -->
	{#if !isThirdParty}
		<Checkbox {form} field="can_use_pat" label={m.canUsePat()} helpText={m.canUsePatHelpText()} />
	{/if}
{/if}
{#if shape.expiry_date && !page.data.object?.is_superuser}
	<TextField
		type="date"
		{form}
		field="expiry_date"
		label={m.expiryDate()}
		helpText={m.userExpiryHelpText()}
		cacheLock={cacheLocks['expiry_date']}
		bind:cachedValue={formDataCache['expiry_date']}
	/>
{/if}
<MarkdownField
	{form}
	field="observation"
	label={m.observation()}
	cacheLock={cacheLocks['observation']}
	bind:cachedValue={formDataCache['observation']}
/>

{#if !formDataCache['user_groups']?.length}
	<span class="text-surface-600-400 pt-5">
		⚠️ {m.createdUserWillHaveNoRights()}
	</span>
{/if}
