<script lang="ts">
	import { enhance, deserialize } from '$app/forms';
	import { m } from '#paraglide/messages.js';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import PortalGrid from '#lib/components/PortalGrid/PortalGrid.svelte';
	import TrustSections from '#lib/components/TrustPortal/TrustSections.svelte';
	import {
		accentStyle,
		controlsFrom,
		subprocessorsFrom,
		TEXT_BLOCKS
	} from '#lib/utils/trustPortal.js';
	import { getModalStore } from '#lib/components/Modals/stores.js';
	import { openEntityPicker } from '#lib/utils/entityPicker.js';
	import { fetchAllByIds } from '#lib/utils/pagination.js';
	import SectionEditor from '#lib/components/PortalEditor/SectionEditor.svelte';
	import { countIncompleteTiles } from '#lib/components/PortalEditor/tile-validation.js';
	import PortalSettingsPanel from '#lib/components/PortalEditor/PortalSettingsPanel.svelte';
	import { SCAFFOLDABLE_MODELS } from '#lib/utils/modelTargets.js';
	import { navData } from '#lib/components/SideBar/navData.js';
	import { getSidebarVisibleItems } from '#lib/utils/sidebar-config.js';
	import { urlParamModelVerboseName } from '#lib/utils/crud.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { failedToast, savedToast, savedToastEnhance } from '#lib/utils/portalActions.js';
	import { superForm } from 'sveltekit-superforms';
	import { page } from '$app/state';
	import { getLocale } from '#paraglide/runtime.js';
	import type { PageData } from './$types';

	const personalFoldersMisconfigured = $derived(
		!!page.data?.settings?.personal_folders && !page.data?.settings?.personal_folders_parent
	);

	// A destination whose module is switched off leads nowhere: same flag rules as the sidebar.
	const visibleNav: Record<string, boolean> = $derived(
		getSidebarVisibleItems(page.data?.featureflags)
	);
	const moduleOff = (model: string) =>
		(navData.items as { name?: string; items?: { name?: string; href?: string }[] }[]).some(
			(section) =>
				(section.items ?? []).some(
					(i) =>
						i.href === `/${model}` &&
						(visibleNav[i.name ?? ''] === false || visibleNav[section.name ?? ''] === false)
				)
		);
	const modelOptions = $derived(
		SCAFFOLDABLE_MODELS.filter((model) => !moduleOff(model))
			.map((model) => ({
				value: model,
				label: safeTranslate(urlParamModelVerboseName(model))
			}))
			.sort((a, b) => a.label.localeCompare(b.label))
	);

	let { data }: { data: PageData } = $props();

	// Static in-app pages a 'navigate' tile can point at (no model behind them). The value
	// is the route path minus the leading slash, so the viewer's goto(`/${target.model}`)
	// reaches it unchanged.
	const PAGE_DESTINATIONS = $derived([
		{ value: 'my-assignments', label: m.myAssignments() },
		{ value: 'auditee-dashboard', label: m.auditDashboard() },
		...(data.quickFormsEnabled ? [{ value: 'my-requests', label: m.myRequests() }] : []),
		...(data.documentsEnabled ? [{ value: 'documents', label: m.documents() }] : [])
	]);
	const toast = getToastStore();
	const modalStore = getModalStore();
	let view = $state<'edit' | 'preview' | 'settings'>('edit');
	let name = $state(data.portal.name);

	// Title auto-saves on blur — no dedicated Save button, available in any view.
	async function saveName() {
		const trimmed = name.trim();
		if (!trimmed) {
			name = data.portal.name;
			return;
		}
		if (trimmed === data.portal.name) return;
		const fd = new FormData();
		fd.append('name', trimmed);
		const res = await fetch('?/updateMeta', { method: 'POST', body: fd });
		const result: any = deserialize(await res.text());
		if (result.type === 'success') {
			data.portal.name = trimmed;
			savedToast(toast);
		}
	}

	// Public documents available to certification tiles — reactive so inline uploads appear at once.
	let docs = $state<any[]>(data.publicDocuments ?? []);

	async function uploadDoc(item: { target: Record<string, string>; title: string }, e: Event) {
		const input = e.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		if (!file) return;
		const fd = new FormData();
		fd.append('file', file);
		fd.append('name', item.title?.trim() || file.name);
		// File the doc in the portal's own folder so the editing analyst keeps visibility
		// of it (without a folder it would default to root).
		if (data.portal.folder?.id) fd.append('folder', data.portal.folder.id);
		const res = await fetch('?/uploadDocument', { method: 'POST', body: fd });
		const result: any = deserialize(await res.text());
		if (result.type === 'success' && result.data?.uploaded) {
			const doc = result.data.uploaded;
			docs.push({ id: doc.id, name: doc.name, token: doc.token });
			item.target.token = doc.token;
			savedToast(toast);
		} else {
			toast.trigger({
				message: result.data?.error ?? m.error(),
				background: 'preset-filled-error-500'
			});
		}
		input.value = '';
	}

	const settingsSuperform = superForm(data.settingsForm, {
		dataType: 'json',
		resetForm: false,
		invalidateAll: true,
		onResult: ({ result }) => {
			if (result.type === 'failure' && result.data?.error) failedToast(toast, result.data.error);
		},
		onUpdated: ({ form }) => {
			if (form.valid) savedToast(toast);
		}
	});

	type Item = {
		id?: string;
		icon: string;
		title: string;
		description: string;
		kind:
			| 'create'
			| 'navigate'
			| 'external'
			| 'metric'
			| 'certificationDocument'
			| 'framework'
			| 'assessment'
			| 'quickForm'
			| (typeof TEXT_BLOCKS)[number];
		target: Record<string, any>;
	};
	type Section = { title: string; description: string; layout: string; items: Item[] };

	let sections = $state<Section[]>(
		((data.portal.content?.sections ?? []) as any[]).map((s) => ({
			title: s.title ?? '',
			description: s.description ?? '',
			layout: s.layout ?? '',
			items: (s.items ?? []).map((i: any) => ({
				id: i.id,
				icon: i.icon ?? '',
				title: i.title ?? '',
				description: i.description ?? '',
				kind: i.kind ?? 'navigate',
				target: i.target ?? {}
			}))
		}))
	);

	// Kinds offered depend on the portal type: internal launcher vs public trust center.
	// 'external' belongs to both.
	const KINDS = $derived(
		data.portal.is_public
			? ['certificationDocument', 'framework', 'external', ...TEXT_BLOCKS]
			: [
					'create',
					'navigate',
					'assessment',
					...(data.quickFormsEnabled ? ['quickForm'] : []),
					'external'
				]
	);

	const METRIC_SOURCES = [
		{ value: '', label: m.manual() },
		{ value: 'frameworks_count', label: m.frameworksMonitored() },
		{ value: 'controls_count', label: m.controlsCovered() }
	];

	const KIND_LABELS: Record<string, string> = {
		create: m.create(),
		navigate: m.navigate(),
		external: m.external(),
		metric: m.metric(),
		certificationDocument: m.certificationDocument(),
		framework: m.framework(),
		subprocessor: m.privacySubProcessor(),
		question: m.question(),
		update: m.update(),
		control: m.control(),
		// The platform calls a ComplianceAssessment an Audit everywhere else, and this
		// tile's own target field is already labelled "Audit setup". "Questionnaire" here
		// only collided with the quick form below it.
		assessment: m.complianceAssessment(),
		quickForm: m.quickForm()
	};

	// Read when the page loaded, completed by the controls picked since.
	let controlStatuses = $state<Record<string, string>>(data.controlStatuses);
	function controlWarning(id?: string): string | null {
		if (!id || controlStatuses[id] === 'active') return null;
		return controlStatuses[id]
			? m.sourceControlNotActive({ status: safeTranslate(controlStatuses[id]) })
			: m.sourceControlNotFound();
	}

	// Bundle the shared option lists / data once for the section + tile editors.
	const ctx = $derived({
		modelOptions,
		pageDestinations: PAGE_DESTINATIONS,
		metricSources: METRIC_SOURCES,
		kinds: KINDS,
		kindLabels: KIND_LABELS,
		snapshots: data.snapshots,
		frameworks: data.frameworks,
		quickForms: data.quickForms ?? [],
		actors: data.actors ?? [],
		publications: data.publications ?? [],
		docs,
		controlWarning,
		documentCatalog: data.documentCatalog ?? [],
		isPublic: data.portal.is_public
	});

	const payload = $derived(JSON.stringify({ sections }));
	// A tile with no target 400s for every clicker, so saving one is never what the
	// author meant. The backend rejects it too; this is what stops them getting there.
	const incompleteTiles = $derived(countIncompleteTiles(sections));

	// 'navigate' targets a model (mandatory) — backfill any tile that lacks one so the
	// select is never silently empty. 'assessment' tiles need a stable id so a click can
	// resolve the author's stored config server-side.
	$effect(() => {
		const fallback = modelOptions[0]?.value;
		for (const sec of sections)
			for (const it of sec.items) {
				if (it.kind === 'navigate' && !it.target.model && fallback) it.target.model = fallback;
				if ((it.kind === 'assessment' || it.kind === 'quickForm') && !it.id)
					it.id = crypto.randomUUID();
			}
	});

	// Preview enrichment: graft the captured snapshot onto framework tiles so the
	// preview shows real donuts (the live /trust page is enriched server-side).
	const snapById = $derived(new Map((data.snapshots ?? []).map((s: any) => [s.id, s])));
	const previewSections = $derived(
		sections.map((sec) => ({
			...sec,
			items: sec.items.map((it) => {
				if (it.kind === 'framework' && it.target.snapshot) {
					const s: any = snapById.get(it.target.snapshot);
					if (s)
						return {
							...it,
							snapshot: {
								display_mode: s.display_mode,
								name: s.name,
								framework_name: s.framework_name,
								summary: s.summary,
								token: s.public_token
							}
						};
				}
				return it;
			})
		}))
	);

	function addSection() {
		sections.push({ title: m.newGroup(), description: '', layout: '', items: [] });
	}
	function removeSection(i: number) {
		sections.splice(i, 1);
	}
	function moveSection(i: number, dir: -1 | 1) {
		const j = i + dir;
		if (j < 0 || j >= sections.length) return;
		[sections[i], sections[j]] = [sections[j], sections[i]];
	}
	const isTextBlock = (kind?: string) => (TEXT_BLOCKS as readonly string[]).includes(kind ?? '');
	function addItem(si: number) {
		// A list of questions or subprocessors is typed in one go.
		const last = sections[si].items.at(-1)?.kind;
		const same = isTextBlock(last);
		sections[si].items.push({
			icon: 'fa-star',
			title: same ? '' : m.newItem(),
			description: '',
			kind: (same ? last : KINDS[0]) as Item['kind'],
			target: {}
		});
	}

	const isSubprocessor = (i: Item) => i.kind === 'subprocessor';
	const newSubprocessors = $derived(
		subprocessorsFrom(
			data.subprocessors,
			sections.flatMap((s) => s.items.filter(isSubprocessor).map((i) => i.title)),
			getLocale()
		)
	);
	function importSubprocessors() {
		const items = newSubprocessors as Item[];
		const existing = sections.find((s) => s.items.some(isSubprocessor));
		if (existing) existing.items.push(...items);
		else sections.push({ title: m.subprocessors(), description: '', layout: '', items });
	}
	const controlItems = $derived(
		sections.flatMap((s) => s.items).filter((i) => i.kind === 'control')
	);
	const controlThemes = $derived([
		...new Set(controlItems.map((i) => i.target.theme?.trim()).filter(Boolean))
	]);
	const outdatedControls = $derived(controlItems.filter((i) => controlWarning(i.target.control)));
	function chooseControls() {
		openEntityPicker(modalStore, {
			endpoint: 'applied-controls',
			title: m.chooseControls(),
			subtitle: m.chooseControlsHelp(),
			secondaryField: 'folder.str',
			scopeFilters: { status: 'active' },
			confirmLabel: m.add(),
			onConfirm: async (ids) => {
				const picked = await fetchAllByIds(fetch, '/applied-controls', ids);
				const known = controlItems.map((i) => i.title);
				const items = controlsFrom(picked, known, safeTranslate) as Item[];
				for (const c of picked) controlStatuses[c.id] = c.status;
				if (items.length) {
					const existing = sections.find((s) => s.items.some((i) => i.kind === 'control'));
					if (existing) existing.items.push(...items);
					else sections.push({ title: m.controls(), description: '', layout: '', items });
				}
				toast.trigger({ message: m.controlsAdded({ count: items.length }) });
			}
		});
	}
	function removeItem(si: number, ii: number) {
		sections[si].items.splice(ii, 1);
	}
	function moveItem(si: number, ii: number, dir: -1 | 1) {
		const items = sections[si].items;
		const j = ii + dir;
		if (j < 0 || j >= items.length) return;
		[items[ii], items[j]] = [items[j], items[ii]];
	}
	function moveItemToGroup(si: number, ii: number, targetSi: number) {
		if (targetSi === si) return;
		const [item] = sections[si].items.splice(ii, 1);
		sections[targetSi].items.push(item);
	}
</script>

<div class="space-y-6 pb-28">
	<div class="flex flex-wrap items-center gap-x-2 gap-y-3">
		<a href="/portal-editor" class="btn-icon btn-sm preset-tonal shrink-0" aria-label={m.back()}>
			<i class="fa-solid fa-arrow-left"></i>
		</a>
		<input
			bind:value={name}
			onblur={saveName}
			aria-label={m.name()}
			size={Math.max(name.length, 8)}
			class="field-sizing-content min-w-0 max-w-md rounded-md border border-transparent bg-transparent px-2 py-1 text-xl font-bold hover:bg-surface-100-900 focus:border-surface-300-700 focus:bg-surface-100-900 focus:outline-none"
		/>
		<span
			class="shrink-0 text-[10px] uppercase rounded-full px-2 py-0.5 {data.portal.status ===
			'published'
				? 'bg-success-500/15 text-success-700'
				: 'bg-surface-200-800 text-surface-500'}">{safeTranslate(data.portal.status)}</span
		>
		<div class="ml-auto flex items-center gap-2">
			<div class="flex items-center gap-1 rounded-lg bg-surface-100-900 p-1">
				<button
					class="btn btn-sm {view === 'edit'
						? 'preset-filled-primary-500'
						: 'text-surface-600-400 hover:bg-surface-200-800'}"
					onclick={() => (view = 'edit')}><i class="fa-solid fa-pen mr-1"></i>{m.edit()}</button
				>
				<button
					class="btn btn-sm {view === 'preview'
						? 'preset-filled-primary-500'
						: 'text-surface-600-400 hover:bg-surface-200-800'}"
					onclick={() => (view = 'preview')}
					><i class="fa-solid fa-eye mr-1"></i>{m.preview()}</button
				>
				<button
					class="btn btn-sm {view === 'settings'
						? 'preset-filled-primary-500'
						: 'text-surface-600-400 hover:bg-surface-200-800'}"
					onclick={() => (view = 'settings')}
					><i class="fa-solid fa-sliders mr-1"></i>{m.settings()}</button
				>
			</div>
			<div class="h-6 w-px bg-surface-200-800"></div>
			{#if data.portal.status === 'published'}
				<a
					href="/portal/{data.portal.id}"
					class="btn-icon btn-sm preset-tonal"
					aria-label={m.openPortal()}><i class="fa-solid fa-arrow-up-right-from-square"></i></a
				>
			{/if}
			<form
				method="POST"
				action="?/duplicate"
				use:enhance={() =>
					({ update }) =>
						update({ navigate: false })}
			>
				<button
					class="btn-icon btn-sm preset-tonal"
					aria-label={m.duplicate()}
					title={m.duplicate()}><i class="fa-solid fa-copy"></i></button
				>
			</form>
		</div>
	</div>

	{#if personalFoldersMisconfigured}
		<aside class="card preset-tonal-warning p-4 text-sm">
			<i class="fa-solid fa-triangle-exclamation mr-2"></i>{m.personalFoldersParentNotSet()}
		</aside>
	{/if}

	{#if view === 'edit'}
		{#if outdatedControls.length}
			<aside class="card preset-tonal-warning p-4 text-sm">
				<i class="fa-solid fa-triangle-exclamation mr-2" aria-hidden="true"
				></i>{m.outdatedControls()}
				<ul class="mt-1 list-disc pl-9">
					{#each outdatedControls as item}<li>{item.title}</li>{/each}
				</ul>
			</aside>
		{/if}
		<datalist id="portal-control-themes">
			{#each controlThemes as theme}<option value={theme}></option>{/each}
		</datalist>
		{#each sections as section, si}
			<SectionEditor
				{section}
				{sections}
				{si}
				{ctx}
				onMoveSection={(dir) => moveSection(si, dir)}
				onRemoveSection={() => removeSection(si)}
				onAddItem={() => addItem(si)}
				onMoveItem={(ii, dir) => moveItem(si, ii, dir)}
				onRemoveItem={(ii) => removeItem(si, ii)}
				onMoveToGroup={(ii, targetSi) => moveItemToGroup(si, ii, targetSi)}
				onUpload={uploadDoc}
			/>
		{/each}

		<button onclick={addSection} class="btn preset-tonal">
			<i class="fa-solid fa-plus mr-1"></i>{m.addGroup()}
		</button>
		{#if data.portal.is_public}
			<button onclick={chooseControls} class="btn preset-tonal">
				<i class="fa-solid fa-shield-halved mr-1"></i>{m.chooseControls()}
			</button>
		{/if}
		{#if data.portal.is_public && newSubprocessors.length}
			<button
				onclick={importSubprocessors}
				class="btn preset-tonal"
				title={m.importSubprocessorsHelp()}
			>
				<i class="fa-solid fa-file-import mr-1"></i>{m.importSubprocessors({
					count: newSubprocessors.length
				})}
			</button>
		{/if}
	{:else if view === 'preview'}
		{#if data.portal.is_public}
			<div
				class="rounded-2xl bg-white p-6 sm:p-8 dark:bg-surface-950"
				style={accentStyle(data.portal.branding?.accent_color)}
			>
				<TrustSections sections={previewSections} preview />
			</div>
		{:else}
			<div class="rounded-2xl bg-linear-to-br from-surface-100-900 to-surface-200-800 p-8">
				<PortalGrid sections={previewSections} />
			</div>
		{/if}
	{:else}
		<PortalSettingsPanel
			superform={settingsSuperform}
			portal={data.portal}
			origin={page.url.origin}
			{toast}
		/>
	{/if}
</div>

{#if view !== 'settings'}
	<div
		class="fixed bottom-0 right-0 left-64 flex items-center justify-end gap-3 border-t border-surface-200-800 bg-surface-50-950/90 px-8 py-3 backdrop-blur"
	>
		{#if incompleteTiles > 0}
			<p class="mr-auto text-sm text-error-600 dark:text-error-400">
				<i class="fa-solid fa-circle-exclamation mr-1"></i>{m.portalTileIncompleteCount({
					count: incompleteTiles
				})}
			</p>
		{/if}
		<form method="POST" action="?/setStatus" use:enhance={savedToastEnhance(toast)}>
			<input
				type="hidden"
				name="status"
				value={data.portal.status === 'published' ? 'draft' : 'published'}
			/>
			<button class="btn preset-tonal">
				{data.portal.status === 'published' ? m.unpublish() : m.publish()}
			</button>
		</form>
		<form
			method="POST"
			action="?/saveContent"
			use:enhance={savedToastEnhance(toast, { reset: false })}
		>
			<input type="hidden" name="payload" value={payload} />
			<button
				class="btn preset-filled-primary-500"
				disabled={incompleteTiles > 0}
				title={incompleteTiles > 0
					? m.portalTileIncompleteCount({ count: incompleteTiles })
					: undefined}
			>
				<i class="fa-solid fa-floppy-disk mr-1"></i>{m.save()}
			</button>
		</form>
	</div>
{/if}
