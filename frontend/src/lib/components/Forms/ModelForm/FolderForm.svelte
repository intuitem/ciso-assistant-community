<script lang="ts">
	import { onMount } from 'svelte';
	import * as m from '#paraglide/messages.js';
	import type { SuperValidated } from 'sveltekit-superforms';
	import FileInput from '../FileInput.svelte';
	import Checkbox from '../Checkbox.svelte';
	import AutocompleteSelect from '../AutocompleteSelect.svelte';
	import EnterpriseFolderFields from '#enterprise/lib/components/Forms/EnterpriseFolderFields.svelte';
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

	// In the enterprise edition, the root folder form only has a default role.
	let onlyEnterpriseFields = $derived(IS_ENTERPRISE && object.content_type === 'GL');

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
{:else}
	<EnterpriseFolderFields {form} {cacheLocks} {object} bind:formDataCache />
	{#if !onlyEnterpriseFields}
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
{/if}
