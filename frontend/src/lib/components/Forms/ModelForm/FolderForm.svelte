<script lang="ts">
	import { onMount } from 'svelte';
	import * as m from '#paraglide/messages.js';
	import type { SuperValidated } from 'sveltekit-superforms';
	import FileInput from '../FileInput.svelte';
	import Checkbox from '../Checkbox.svelte';
	import AutocompleteSelect from '../AutocompleteSelect.svelte';
	import FolderTreeSelect from '../FolderTreeSelect.svelte';
	import type { CacheLock, ModelInfo } from '#lib/utils/types.js';
	import { IS_ENTERPRISE } from '#lib/utils/constants.js';

	interface Props {
		form: SuperValidated<any>;
		importFolder?: boolean;
		cacheLocks?: Record<string, CacheLock>;
		formDataCache?: Record<string, any>;
		initialData?: Record<string, any>;
		object?: any;
		model: ModelInfo;
	}

	let {
		form,
		importFolder = false,
		cacheLocks = {},
		formDataCache = $bindable({}),
		initialData = {},
		object = {},
		model
	}: Props = $props();

	// (The `"default_role"` is an enterprise edition feature).
	// We want to hide the `"default_role"` field `Select` for enclave folders.
	let displayDefaultRoleSelect = $derived(object.content_type !== 'EN');

	let isRootFolder = $derived(object.content_type === 'GL');

	onMount(() => {
		const isEdit = Boolean(object?.id);
		if (!isEdit && form.data?.create_iam_groups !== true) {
			form.form.update((currentData) => ({
				...currentData,
				create_iam_groups: true
			}));
		}
	});
</script>

{#if importFolder}
	<FileInput
		{form}
		allowPaste={true}
		field="file"
		label={m.file()}
		allowedExtensions={['bak', 'zip']}
		helpText={m.importFolderHelpText()}
	/>
	<Checkbox
		{form}
		field="load_missing_libraries"
		label={m.loadMissingLibraries()}
		helpText={m.loadMissingLibrariesHelpText()}
	/>
	<Checkbox
		{form}
		field="create_missing_asset_classes"
		label={m.createMissingAssetClasses()}
		helpText={m.createMissingAssetClassesHelpText()}
	/>
{:else if IS_ENTERPRISE && isRootFolder}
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
{:else}
	<!-- The `Folder.parent_folder` edition is an enterprise edition feature. -->
	{#if IS_ENTERPRISE}
		<FolderTreeSelect
			{form}
			field="parent_folder"
			optionsSelf={object}
			cacheLock={cacheLocks['parent_folder']}
			bind:cachedValue={formDataCache['parent_folder']}
			label={m.parentDomain()}
		/>
		{#if displayDefaultRoleSelect}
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
	{/if}
	<AutocompleteSelect
		multiple
		{form}
		createFromSelection={true}
		optionsEndpoint="filtering-labels"
		optionsLabelField="label"
		field="filtering_labels"
		helpText={m.labelsHelpText()}
		label={m.labels()}
		translateOptions={false}
		allowUserOptions="append"
	/>
	<Checkbox
		{form}
		field="create_iam_groups"
		label={m.createIamGroups()}
		helpText={m.whenEnabledIamGroupsAreCreatedAutomatically()}
	/>
{/if}
