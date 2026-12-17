<script lang="ts">
	import Panel from '#lib/components/PortalEditor/Panel.svelte';
	import { GHOST, GHOST_DELETE, NEUTRAL } from '#lib/components/PortalEditor/styles.js';
	import { enhance } from '$app/forms';
	import { m } from '#paraglide/messages.js';
	import { getModalStore } from '#lib/components/Modals/stores.js';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import { superForm } from 'sveltekit-superforms';
	import AutocompleteSelect from '#lib/components/Forms/AutocompleteSelect.svelte';
	import FolderTreeSelect from '#lib/components/Forms/FolderTreeSelect.svelte';
	import Overlay from '#lib/components/PortalEditor/Overlay.svelte';
	import { confirmDeleteForm, failedToast, savedToast } from '#lib/utils/portalActions.js';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	const modalStore = getModalStore();
	const toast = getToastStore();
	const confirmDelete = (e: MouseEvent, name: string) => confirmDeleteForm(modalStore, e, name);

	// The server's refusals carry no form, which superforms would drop without a word.
	const onResult = ({ result, cancel }: { result: any; cancel: () => void }) => {
		if (result.type !== 'failure' || result.data?.form) return;
		failedToast(toast, result.data?.error);
		cancel();
	};

	// The audit picker keeps showing its choice after the form is reset, unless remounted.
	let created = $state(0);
	const createSuperform = superForm(data.createForm, {
		dataType: 'json',
		resetForm: true,
		invalidateAll: true,
		onResult,
		onUpdated: ({ form }) => {
			if (!form.valid) return;
			savedToast(toast);
			created++;
		}
	});
	const { form: createData, enhance: createEnhance } = createSuperform;

	const auditOptions = $derived(
		(data.audits ?? [])
			.filter((a: any) => !$createData.folder || a.folder?.id === $createData.folder)
			.map((a: any) => ({ label: a.name, value: a.id }))
	);
	const selectedAudit = $derived(
		(data.audits ?? []).find((a: any) => a.id === $createData.source_audit)
	);
	// IG definitions live on the framework endpoint (the audit list only carries {id, str}).
	const frameworkIgs = $derived(
		new Map(
			(data.frameworks ?? []).map((f: any) => [f.id, f.implementation_groups_definition ?? []])
		)
	);
	const igOptionsFor = (audit: any) =>
		(frameworkIgs.get(audit?.framework?.id) ?? []).map((ig: any) => ({
			label: ig.name ?? ig.ref_id,
			value: ig.ref_id
		}));
	// Implementation groups offered by the selected audit's framework.
	const igOptions = $derived(igOptionsFor(selectedAudit));

	$effect(() => {
		if ($createData.source_audit && !auditOptions.some((o) => o.value === $createData.source_audit))
			$createData.source_audit = undefined as any;
	});

	// Start from the audit's own implementation groups: without them, the requirements it
	// leaves out would show as not assessed. The audit list only carries their names.
	let loadingGroups = $state(false);
	let lastRequest = 0;
	async function preselectGroups(audit: string | undefined) {
		const request = ++lastRequest;
		loadingGroups = !!audit;
		if (!audit) return;
		const res = await fetch(`/compliance-assessments/${audit}/object`).catch(() => null);
		const source = res?.ok ? await res.json().catch(() => null) : null;
		if (request !== lastRequest) return;
		if (source) $createData.implementation_groups = source.selected_implementation_groups ?? [];
		else {
			$createData.source_audit = undefined as any;
			created++;
			failedToast(toast, undefined);
		}
		loadingGroups = false;
	}
	let lastAudit: string | undefined = undefined;
	$effect(() => {
		const cur = $createData.source_audit as string | undefined;
		if (cur !== lastAudit) {
			lastAudit = cur;
			$createData.implementation_groups = [];
			preselectGroups(cur);
		}
	});

	// --- Edit (name + implementation groups + display mode) ---
	const DISPLAY_MODES = [
		{ value: 'both', label: () => m.displayScoreAndResult() },
		{ value: 'score', label: () => m.displayScoreOnly() },
		{ value: 'result', label: () => m.displayResultOnly() }
	];

	let editing = $state<any>(null);
	const editSuperform = superForm(data.editForm, {
		dataType: 'json',
		resetForm: false,
		invalidateAll: true,
		onResult,
		onUpdated: ({ form }) => {
			if (form.valid) {
				savedToast(toast);
				editing = null;
			}
		}
	});
	const { form: editData, enhance: editEnhance } = editSuperform;

	const editIgOptions = $derived(
		igOptionsFor((data.audits ?? []).find((x: any) => x.id === editing?.source_audit?.id))
	);

	const groupKey = (groups: any) => [...(groups ?? [])].sort().join();
	const regrouped = $derived(
		groupKey($editData.implementation_groups) !== groupKey(editing?.implementation_groups)
	);

	function openEdit(snap: any) {
		editing = snap;
		editData.set({
			id: snap.id,
			name: snap.name,
			implementation_groups: snap.implementation_groups ?? [],
			display_mode: snap.display_mode ?? 'both',
			show_requirements: snap.show_requirements
		});
	}

	let diff = $state<any>(null);

	const previewEnhance =
		() =>
		async ({ result }: { result: any }) => {
			if (result.type === 'success' && result.data?.diff) diff = result.data.diff;
			else if (result.type === 'failure') failedToast(toast, result.data?.error);
		};

	const applyEnhance =
		() =>
		async ({ result, update }: { result: any; update: any }) => {
			await update({ navigate: false });
			if (result.type === 'success') {
				savedToast(toast);
				diff = null;
			} else if (result.type === 'failure') failedToast(toast, result.data?.error);
		};

	const METRICS = [
		{ key: 'compliant', label: () => m.compliant() },
		{ key: 'partially_compliant', label: () => m.partiallyCompliant() },
		{ key: 'non_compliant', label: () => m.nonCompliant() },
		{ key: 'not_applicable', label: () => m.notApplicable() },
		{ key: 'not_assessed', label: () => m.notAssessed() },
		{ key: 'requirement_count', label: () => m.requirements() },
		{ key: 'score', label: () => m.score() }
	];

	function delta(a: number | null | undefined, b: number | null | undefined) {
		const x = (b ?? 0) - (a ?? 0);
		if (x === 0) return '';
		return x > 0 ? `+${x}` : `${x}`;
	}

	function deltaClass(d: string) {
		if (d.startsWith('+')) return 'text-success-600';
		if (d.startsWith('-')) return 'text-error-600';
		return 'text-surface-400';
	}

	const diffRows = $derived.by(() => {
		if (!diff) return [];
		const rows = METRICS.map((mt) => ({
			label: mt.label(),
			current: diff.current[mt.key],
			next: diff.next[mt.key]
		}));
		rows.push({
			label: m.controlsCovered(),
			current: diff.controlsCurrent,
			next: diff.controlsNext
		});
		return rows;
	});
</script>

<div class="space-y-6">
	<div class="flex items-center gap-3">
		<a href="/portal-editor" class="btn-icon btn-sm {NEUTRAL} shrink-0" aria-label={m.back()}>
			<i class="fa-solid fa-arrow-left"></i>
		</a>
		<h1 class="text-xl font-bold">{m.frameworkSnapshots()}</h1>
	</div>
	<p class="text-sm text-surface-600-400">{m.frameworkSnapshotsHelp()}</p>

	<Panel title={m.newSnapshot()}>
		<div class="p-6">
			<form method="POST" action="?/create" use:createEnhance class="space-y-3">
				<div class="grid gap-3 sm:grid-cols-2">
					<label class="text-sm">
						<span class="block font-semibold">{m.name()}</span>
						<input bind:value={$createData.name} required class="input w-full rounded-md text-sm" />
					</label>
					<FolderTreeSelect form={createSuperform} field="folder" nullable label={m.domain()} />
				</div>
				{#key `${$createData.folder} ${created}`}
					<AutocompleteSelect
						form={createSuperform}
						field="source_audit"
						options={auditOptions}
						label={m.audit()}
					/>
				{/key}
				{#key `${$createData.source_audit} ${loadingGroups}`}
					<AutocompleteSelect
						form={createSuperform}
						field="implementation_groups"
						multiple
						options={igOptions}
						disabled={!selectedAudit || loadingGroups}
						label={m.implementationGroups()}
						helpText={m.implementationGroupsAllHelp()}
					/>
				{/key}
				<div class="text-sm">
					<label class="flex items-center gap-2 font-semibold">
						<input type="checkbox" bind:checked={$createData.show_requirements} class="checkbox" />
						{m.showRequirements()}
					</label>
					<p class="mt-1 text-surface-600-400">{m.showRequirementsHelp()}</p>
				</div>
				<button class="btn btn-sm preset-filled-primary-500" disabled={loadingGroups}>
					<i class="fa-solid fa-plus mr-1"></i>{m.add()}
				</button>
			</form>
		</div>
	</Panel>

	<Panel title={m.frameworkSnapshots()} count={data.snapshots.length}>
		<div class="divide-y divide-surface-200-800">
			{#each data.snapshots as s}
				<div class="flex items-center justify-between gap-2 px-6 py-3 hover:bg-primary-500/5">
					<div class="flex items-center gap-3">
						<i class="fa-solid fa-chart-pie text-primary-600-400"></i>
						<span class="font-semibold">{s.name}</span>
						<span class="text-xs text-surface-600-400">{s.framework_name}</span>
						{#if s.summary?.requirement_count != null}
							<span class="text-xs text-surface-600-400"
								>· {s.summary.requirement_count} {m.requirements()}</span
							>
						{/if}
						{#if !s.show_requirements}
							<span class="text-xs text-surface-600-400">· {m.summaryOnly()}</span>
						{/if}
						{#if s.synced_at}
							<span class="text-xs text-surface-600-400"
								>{m.lastSynced()}: {new Date(s.synced_at).toLocaleDateString()}</span
							>
						{/if}
					</div>
					<div class="flex items-center gap-2">
						<button
							type="button"
							onclick={() => openEdit(s)}
							class={GHOST}
							title={m.edit()}
							aria-label={m.edit()}><i class="fa-solid fa-pen"></i></button
						>
						<form method="POST" action="?/preview" use:enhance={previewEnhance}>
							<input type="hidden" name="id" value={s.id} />
							<button class="btn btn-sm {NEUTRAL}" title={m.sync()} aria-label={m.sync()}>
								<i class="fa-solid fa-rotate mr-1"></i>{m.sync()}
							</button>
						</form>
						<form
							method="POST"
							action="?/delete"
							use:enhance={() =>
								({ update }) =>
									update({ navigate: false })}
						>
							<input type="hidden" name="id" value={s.id} />
							<button
								type="button"
								onclick={(e) => confirmDelete(e, s.name)}
								class={GHOST_DELETE}
								aria-label={m.delete()}
								title={m.delete()}><i class="fa-solid fa-trash"></i></button
							>
						</form>
					</div>
				</div>
			{:else}
				<p class="px-6 py-4 text-sm text-surface-600-400">{m.noFrameworkSnapshots()}</p>
			{/each}
		</div>
	</Panel>
</div>

{#if diff}
	<Overlay onclose={() => (diff = null)} width="max-w-lg">
		<div class="flex items-center justify-between">
			<h2 class="text-lg font-bold">{m.reviewChanges()}</h2>
			<button onclick={() => (diff = null)} class={GHOST} aria-label={m.close()}>
				<i class="fa-solid fa-xmark"></i>
			</button>
		</div>
		<p class="text-sm text-surface-600-400">{diff.name}</p>
		<table class="w-full text-sm">
			<thead>
				<tr class="border-b border-surface-200-800 text-left text-surface-600-400">
					<th class="py-1.5 font-medium"></th>
					<th class="py-1.5 text-right font-medium">{m.currentValue()}</th>
					<th class="py-1.5 text-right font-medium">{m.proposedValue()}</th>
					<th class="py-1.5 text-right font-medium">Δ</th>
				</tr>
			</thead>
			<tbody>
				{#each diffRows as row}
					{@const d = delta(row.current, row.next)}
					<tr class="border-b border-surface-100-900">
						<td class="py-1.5">{row.label}</td>
						<td class="py-1.5 text-right text-surface-600-400">{row.current ?? '—'}</td>
						<td class="py-1.5 text-right font-medium">{row.next ?? '—'}</td>
						<td class="py-1.5 text-right {deltaClass(d)}">{d || '·'}</td>
					</tr>
				{/each}
			</tbody>
		</table>
		<div class="flex justify-end gap-2">
			<button onclick={() => (diff = null)} class="btn btn-sm {NEUTRAL}">{m.cancel()}</button>
			<form method="POST" action="?/sync" use:enhance={applyEnhance}>
				<input type="hidden" name="id" value={diff.id} />
				<button class="btn btn-sm preset-filled-primary-500">
					<i class="fa-solid fa-rotate mr-1"></i>{m.applySync()}
				</button>
			</form>
		</div>
	</Overlay>
{/if}

{#if editing}
	<Overlay onclose={() => (editing = null)} width="max-w-lg">
		<div class="flex items-center justify-between">
			<h2 class="text-lg font-bold">{m.edit()} — {editing.framework_name || editing.name}</h2>
			<button onclick={() => (editing = null)} class={GHOST} aria-label={m.close()}
				><i class="fa-solid fa-xmark"></i></button
			>
		</div>
		<form method="POST" action="?/update" use:editEnhance class="space-y-3">
			<label class="block text-sm">
				<span class="block font-semibold">{m.name()}</span>
				<input bind:value={$editData.name} required class="input w-full rounded-md text-sm" />
			</label>
			{#key editing.id}
				<AutocompleteSelect
					form={editSuperform}
					field="implementation_groups"
					multiple
					options={editIgOptions}
					label={m.implementationGroups()}
					helpText={m.implementationGroupsAllHelp()}
				/>
			{/key}
			<label class="block text-sm">
				<span class="block font-semibold">{m.report()}</span>
				<select bind:value={$editData.display_mode} class="select w-full rounded-md text-sm">
					{#each DISPLAY_MODES as mode}<option value={mode.value}>{mode.label()}</option>{/each}
				</select>
			</label>
			<div class="text-sm">
				<label class="flex items-center gap-2 font-semibold">
					<input type="checkbox" bind:checked={$editData.show_requirements} class="checkbox" />
					{m.showRequirements()}
				</label>
				<p class="mt-1 text-surface-600-400">{m.showRequirementsHelp()}</p>
			</div>
			{#if regrouped}
				<p class="text-xs text-surface-600-400">{m.snapshotEditResyncHelp()}</p>
			{/if}
			<div class="flex justify-end gap-2">
				<button type="button" onclick={() => (editing = null)} class="btn btn-sm {NEUTRAL}"
					>{m.cancel()}</button
				>
				<button class="btn btn-sm preset-filled-primary-500">{m.save()}</button>
			</div>
		</form>
	</Overlay>
{/if}
