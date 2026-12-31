<script lang="ts">
	import HiddenInput from '../HiddenInput.svelte';
	import FileInput from '../FileInput.svelte';
	import AutocompleteSelect from '../AutocompleteSelect.svelte';
	import TextField from '#lib/components/Forms/TextField.svelte';
	import Select from '#lib/components/Forms/Select.svelte';
	import type { SuperValidated } from 'sveltekit-superforms';
	import type { ModelInfo, CacheLock } from '#lib/utils/types.js';
	import { onMount } from 'svelte';
	import { m } from '#paraglide/messages.js';
	import { page } from '$app/state';
	import { get } from 'svelte/store';
	import { evidenceNameFromFilename } from '#lib/utils/evidenceName.js';

	interface Props {
		form: SuperValidated<any>;
		model: ModelInfo;
		cacheLocks?: Record<string, CacheLock>;
		formDataCache?: Record<string, any>;
		initialData?: Record<string, any>;
		context: string;
		object?: any;
	}

	let {
		form,
		model,
		cacheLocks = {},
		formDataCache = $bindable({}),
		initialData = {},
		object = {},
		context
	}: Props = $props();

	let proposedName: string | null = null;

	// Any edit ends the proposal, even if the same name is typed again later.
	onMount(() =>
		(form as any).form.subscribe((data: Record<string, unknown> | undefined) => {
			if (data?.name !== proposedName) proposedName = null;
		})
	);

	function handleAttachmentChange(event: Event) {
		const file = (event.currentTarget as HTMLInputElement | null)?.files?.[0];
		if (!file) return;

		// ModelForm passes the superForm object at runtime despite the prop type.
		const formStore = (form as any).form;
		const currentName = String((get(formStore) as Record<string, unknown> | undefined)?.name ?? '');
		const isEmpty = currentName.trim() === '';
		const isStillProposed = proposedName !== null && currentName === proposedName;
		if (!isEmpty && !isStillProposed) return;

		const nextName = evidenceNameFromFilename(file.name);
		if (!nextName) return;
		proposedName = nextName;
		formStore.update((currentData: Record<string, unknown>) => ({
			...currentData,
			name: nextName
		}));
	}

	onMount(async () => {
		if (!model.selectOptions) {
			const selectOptions = {
				status: await fetch('/evidences/status').then((r) => r.json())
			};
			model.selectOptions = selectOptions;
		}
	});
</script>

<HiddenInput {form} field="applied_controls" />
<HiddenInput {form} field="requirement_assessments" />
<HiddenInput {form} field="findings" />
<HiddenInput {form} field="findings_assessments" />
<HiddenInput {form} field="security_exceptions" />
<HiddenInput {form} field="timeline_entries" />
<HiddenInput {form} field="contracts" />
<HiddenInput {form} field="task_templates" />

{#if context !== 'edit'}
	<FileInput
		{form}
		allowPaste={true}
		helpText={object.attachment
			? `${m.attachmentWarningText()}: ${object.attachment}`
			: m.attachmentHelpText()}
		field="attachment"
		label={m.attachment()}
		allowedExtensions={'*'}
		onchange={handleAttachmentChange}
	/>
{/if}
{#if context !== 'edit'}
	<TextField
		{form}
		field="link"
		label={m.link()}
		helpText={m.linkHelpText()}
		cacheLock={cacheLocks['link']}
		bind:cachedValue={formDataCache['link']}
	/>
{/if}
{#if !page.data?.user?.is_third_party}
	<AutocompleteSelect
		multiple
		{form}
		createFromSelection={true}
		optionsEndpoint="filtering-labels"
		optionsLabelField="label"
		field="filtering_labels"
		translateOptions={false}
		helpText={m.labelsHelpText()}
		label={m.labels()}
		allowUserOptions="append"
	/>

	<AutocompleteSelect
		{form}
		multiple
		optionsEndpoint="actors"
		lazy
		optionsLabelField="str"
		optionsInfoFields={{
			fields: [{ field: 'type', translate: true }],
			position: 'prefix'
		}}
		field="owner"
		cacheLock={cacheLocks['owner']}
		bind:cachedValue={formDataCache['owner']}
		label={m.owner()}
	/>
{/if}

<!-- Evidence status is an auditor-side review decision: respondents deposit
	 evidence but must not set/change its status (e.g. self-approve). -->
{#if !page.data?.user?.is_third_party}
	<Select
		{form}
		options={model.selectOptions?.status}
		field="status"
		label={m.status()}
		disableDoubleDash={true}
		cacheLock={cacheLocks['status']}
		bind:cachedValue={formDataCache['status']}
	/>
{/if}

<TextField
	type="date"
	{form}
	field="expiry_date"
	label={m.expiryDate()}
	cacheLock={cacheLocks['expiry_date']}
	bind:cachedValue={formDataCache['expiry_date']}
/>
