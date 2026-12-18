<script lang="ts">
	import * as m from '#paraglide/messages.js';
	import type { SuperValidated } from 'sveltekit-superforms';
	import AutocompleteSelect from '#lib/components/Forms/AutocompleteSelect.svelte';
	import FolderTreeSelect from '#lib/components/Forms/FolderTreeSelect.svelte';
	import type { CacheLock } from '#lib/utils/types.js';

	interface Props {
		form: SuperValidated<any>;
		cacheLocks?: Record<string, CacheLock>;
		formDataCache?: Record<string, any>;
		object?: any;
	}

	let { form, cacheLocks = {}, formDataCache = $bindable({}), object = {} }: Props = $props();

	// The root folder has no parent, and enclaves have no default role.
	const isRootFolder = $derived(object.content_type === 'GL');
	const isEnclave = $derived(object.content_type === 'EN');
</script>

{#if !isRootFolder}
	<FolderTreeSelect
		{form}
		field="parent_folder"
		optionsSelf={object}
		cacheLock={cacheLocks['parent_folder']}
		bind:cachedValue={formDataCache['parent_folder']}
		label={m.parentDomain()}
	/>
{/if}
{#if !isEnclave}
	<AutocompleteSelect
		{form}
		translateOptions={false}
		optionsEndpoint="roles?read_only=true"
		field="default_role"
		nullable={true}
		cacheLock={cacheLocks['default_role']}
		bind:cachedValue={formDataCache['default_role']}
		label={m.defaultRole()}
		helpText={m.defaultRoleHelpText()}
	/>
{/if}
