<script lang="ts">
	import AutocompleteSelect from '../AutocompleteSelect.svelte';
	import TextField from '../TextField.svelte';
	import MarkdownField from '#lib/components/Forms/MarkdownField.svelte';
	import Select from '../Select.svelte';
	import Dropdown from '#lib/components/Dropdown/Dropdown.svelte';
	import type { CacheLock, ModelInfo } from '#lib/utils/types.js';
	import type { SuperValidated } from 'sveltekit-superforms';
	import { m } from '#paraglide/messages.js';

	interface Props {
		form: SuperValidated<any>;
		model: ModelInfo;
		cacheLocks?: Record<string, CacheLock>;
		formDataCache?: Record<string, any>;
		initialData?: Record<string, any>;
		object?: any;
	}

	let {
		form,
		model,
		cacheLocks = {},
		formDataCache = $bindable({}),
		initialData = {},
		object = {}
	}: Props = $props();
</script>

<AutocompleteSelect
	{form}
	optionsEndpoint="actors?user__is_third_party=False"
	lazy
	optionsLabelField="str"
	optionsInfoFields={{
		fields: [{ field: 'type', translate: true }],
		position: 'prefix'
	}}
	field="author"
	cacheLock={cacheLocks['author']}
	bind:cachedValue={formDataCache['author']}
	nullable={true}
	label={m.author()}
/>
<AutocompleteSelect
	{form}
	optionsEndpoint="terminologies?field_path=accreditation.category&is_visible=true"
	optionsLabelField="translated_name"
	field="category"
	label={m.category()}
	cacheLock={cacheLocks['category']}
	bind:cachedValue={formDataCache['category']}
/>

<AutocompleteSelect
	{form}
	optionsEndpoint="terminologies?field_path=accreditation.status&is_visible=true"
	optionsLabelField="translated_name"
	field="status"
	label={m.status()}
	cacheLock={cacheLocks['status']}
	bind:cachedValue={formDataCache['status']}
/>
<AutocompleteSelect
	{form}
	optionsEndpoint="generic-collections"
	optionsLabelField="auto"
	optionsExtraFields={[['folder', 'str']]}
	field="linked_collection"
	cacheLock={cacheLocks['linked_collection']}
	bind:cachedValue={formDataCache['linked_collection']}
	nullable={true}
	label={m.linkedCollection()}
/>
<AutocompleteSelect
	{form}
	optionsEndpoint="assets"
	optionsExtraFields={[['folder', 'str']]}
	field="asset"
	cacheLock={cacheLocks['asset']}
	bind:cachedValue={formDataCache['asset']}
	nullable={true}
	label={m.asset()}
/>

<AutocompleteSelect
	{form}
	optionsEndpoint="entities?relationship__name=accreditation_authority"
	field="authority"
	cacheLock={cacheLocks['authority']}
	bind:cachedValue={formDataCache['authority']}
	nullable={true}
	label={m.authority()}
	helpText={m.regulatoryAuthorityHelpText()}
/>

<TextField
	{form}
	field="authority_name"
	cacheLock={cacheLocks['authority_name']}
	bind:cachedValue={formDataCache['authority_name']}
	label={m.authorityName()}
	helpText={m.authorityNameHelpText()}
/>

<AutocompleteSelect
	{form}
	optionsEndpoint="assets"
	lazy
	optionsLabelField="auto"
	optionsExtraFields={[['folder', 'str']]}
	field="asset"
	cacheLock={cacheLocks['asset']}
	bind:cachedValue={formDataCache['asset']}
	nullable={true}
	label={m.asset()}
/>

<Dropdown open={false} style="hover:text-primary-700" icon="fa-solid fa-list" header={m.more()}>
	<AutocompleteSelect
		{form}
		optionsEndpoint="compliance-assessments"
		optionsLabelField="auto"
		optionsExtraFields={[['folder', 'str']]}
		field="checklist"
		cacheLock={cacheLocks['checklist']}
		bind:cachedValue={formDataCache['checklist']}
		nullable={true}
		label={m.checklist()}
	/>
	<TextField
		type="date"
		{form}
		field="commission_date"
		cacheLock={cacheLocks['commission_date']}
		bind:cachedValue={formDataCache['commission_date']}
		label={m.commissionDate()}
	/>
	<TextField
		type="number"
		step="1"
		{form}
		field="duration_months"
		cacheLock={cacheLocks['duration_months']}
		bind:cachedValue={formDataCache['duration_months']}
		label={m.durationMonths()}
	/>
	<TextField
		type="date"
		{form}
		field="expiry_date"
		cacheLock={cacheLocks['expiry_date']}
		bind:cachedValue={formDataCache['expiry_date']}
		label={m.expiryDate()}
		helpText={m.accreditationExpiryHelpText()}
	/>
	<AutocompleteSelect
		multiple
		{form}
		optionsEndpoint="evidences"
		lazy
		optionsLabelField="auto"
		field="decision_evidence"
		cacheLock={cacheLocks['decision_evidence']}
		bind:cachedValue={formDataCache['decision_evidence']}
		label={m.decisionEvidence()}
		helpText={m.decisionEvidenceHelpText()}
	/>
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
	<MarkdownField
		{form}
		field="observation"
		label={m.observation()}
		helpText={m.observationHelpText()}
		cacheLock={cacheLocks['observation']}
		bind:cachedValue={formDataCache['observation']}
	/>
</Dropdown>
