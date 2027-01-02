<script lang="ts">
	import AutocompleteSelect from '../AutocompleteSelect.svelte';
	import Select from '../Select.svelte';
	import TextField from '#lib/components/Forms/TextField.svelte';
	import type { SuperValidated } from 'sveltekit-superforms';
	import type { ModelInfo, CacheLock } from '#lib/utils/types.js';
	import { m } from '#paraglide/messages.js';

	interface Props {
		form: SuperValidated<any>;
		model: ModelInfo;
		cacheLocks?: Record<string, CacheLock>;
		formDataCache?: Record<string, any>;
		initialData?: Record<string, any>;
	}

	let {
		form,
		model,
		cacheLocks = {},
		formDataCache = $bindable({}),
		initialData = {}
	}: Props = $props();
</script>

<Select
	{form}
	options={model.selectOptions['lc_status']}
	disableDoubleDash={true}
	field="lc_status"
	label={m.lcStatus()}
	cacheLock={cacheLocks['lc_status']}
	bind:cachedValue={formDataCache['lc_status']}
/>
<AutocompleteSelect
	multiple
	{form}
	optionsEndpoint="actors?user__is_third_party=False"
	lazy
	optionsLabelField="str"
	optionsInfoFields={{
		fields: [{ field: 'type', translate: true }],
		position: 'prefix'
	}}
	field="default_assignee"
	cacheLock={cacheLocks['default_assignee']}
	bind:cachedValue={formDataCache['default_assignee']}
	label={m.defaultAssignee()}
	helpText={m.defaultAssigneeHelpText()}
/>
<TextField
	{form}
	field="reference_link"
	label={m.referenceLink()}
	helpText={m.perimeterLinkHelpText()}
	cacheLock={cacheLocks['reference_link']}
	bind:cachedValue={formDataCache['reference_link']}
/>
