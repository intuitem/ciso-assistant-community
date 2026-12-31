<script lang="ts">
	import MultiSelect from 'svelte-multiselect';
	import { defaults, superForm } from 'sveltekit-superforms';
	import { zod4 as zod } from 'sveltekit-superforms/adapters';
	import { z } from 'zod';
	import FolderTreeSelect from '#lib/components/Forms/FolderTreeSelect.svelte';
	import { m } from '#paraglide/messages.js';

	interface Props {
		id: string;
		labels: string[];
		folder: string;
		showLabels: boolean;
		onChange: (patch: Record<string, unknown>) => void;
	}

	let { id, labels, folder, showLabels, onChange }: Props = $props();

	let selected = $derived(labels);

	const schema = z.object({ filter_folder: z.string().nullable() });
	const folderForm = superForm(defaults({ filter_folder: folder || null }, zod(schema)), {
		id: `reference-filters-${id}`,
		dataType: 'json',
		taintedMessage: false,
		SPA: true,
		validators: zod(schema)
	});
	$effect(() => folderForm.form.set({ filter_folder: folder || null }));

	async function loadLabels({
		search,
		offset,
		limit
	}: {
		search: string;
		offset: number;
		limit: number;
	}) {
		const params = new URLSearchParams({
			search,
			offset: String(offset),
			limit: String(limit),
			ordering: 'label'
		});
		const response = await fetch(`/filtering-labels/autocomplete?${params}`);
		if (!response.ok) throw new Error(`Could not load labels (${response.status})`);
		const page: { results: { label: string }[]; next: string | null } = await response.json();
		return { options: page.results.map(({ label }) => label), hasMore: page.next !== null };
	}
</script>

<!-- The builder flags unsaved changes on any bubbling input, searches included. -->
<div role="group" class="contents" oninput={(event) => event.stopPropagation()}>
	{#if showLabels}
		<div class="flex items-center gap-1.5">
			<span class="text-xs text-surface-600-400">{m.labels()}</span>
			<MultiSelect
				bind:selected
				onchange={() => onChange({ filtering_labels: selected })}
				loadOptions={{ fetch: loadLabels, batchSize: 50, debounceMs: 300 }}
				placeholder={labels.length ? '' : m.typeToSearch()}
				noMatchingOptionsMsg={m.noResultFound()}
				aria-label={m.labels()}
				outerDivClass="!input !bg-surface-100-900 !px-2 !flex min-w-64 text-xs"
				liSelectedClass="!chip !bg-surface-300-700 !text-surface-900-100"
				inputClass="focus:ring-0! focus:outline-hidden!"
			/>
		</div>
	{/if}
	<div class="flex items-center gap-1.5">
		<span class="text-xs text-surface-600-400">{m.domain()}</span>
		<div class="w-64">
			<FolderTreeSelect
				form={folderForm}
				field="filter_folder"
				nullable
				writePermission={null}
				onChange={(value) => onChange({ folder: value })}
			/>
		</div>
	</div>
</div>
