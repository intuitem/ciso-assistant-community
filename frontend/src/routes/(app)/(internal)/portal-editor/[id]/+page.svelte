<script lang="ts">
	import { tick } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import { enhance, deserialize } from '$app/forms';
	import { beforeNavigate, invalidateAll } from '$app/navigation';
	import { m } from '#paraglide/messages.js';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import PortalGrid from '#lib/components/PortalGrid/PortalGrid.svelte';
	import TrustPortal from '#lib/components/TrustPortal/TrustPortal.svelte';
	import Overlay from '#lib/components/PortalEditor/Overlay.svelte';
	import {
		controlsFrom,
		newControlNames,
		subprocessorsFrom,
		TEXT_BLOCKS
	} from '#lib/utils/trustPortal.js';
	import { getModalStore } from '#lib/components/Modals/stores.js';
	import { openEntityPicker } from '#lib/utils/entityPicker.js';
	import { fetchAllByIds } from '#lib/utils/pagination.js';
	import SectionEditor from '#lib/components/PortalEditor/SectionEditor.svelte';
	import { NEUTRAL } from '#lib/components/PortalEditor/styles.js';
	import SectionStarter, { type Starter } from '#lib/components/PortalEditor/SectionStarter.svelte';
	import {
		contentKey,
		countIncompleteTiles,
		tileMissingField
	} from '#lib/components/PortalEditor/tile-validation.js';
	import PortalSettingsPanel from '#lib/components/PortalEditor/PortalSettingsPanel.svelte';
	import { SCAFFOLDABLE_MODELS } from '#lib/utils/modelTargets.js';
	import { navData } from '#lib/components/SideBar/navData.js';
	import { getSidebarVisibleItems } from '#lib/utils/sidebar-config.js';
	import { urlParamModelVerboseName } from '#lib/utils/crud.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { failedToast, savedToast } from '#lib/utils/portalActions.js';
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
			docs.push(doc);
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
		SPA: true,
		taintedMessage: false,
		// Reloading the page data must not undo settings still being edited.
		applyAction: 'never'
	});
	const settingsData = settingsSuperform.form;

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
		text: m.text(),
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

	// Set once the author tried to publish: until then, unfinished items are not errors.
	let showIssues = $state(false);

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
		showIssues,
		controlWarning,
		documentCatalog: data.documentCatalog ?? [],
		isPublic: data.portal.is_public
	});

	// A draft can be saved unfinished. Published, an item with no target fails for every
	// visitor: the backend refuses it, and this stops the author before that.
	const incompleteTiles = $derived(countIncompleteTiles(sections));
	const published = $derived(data.portal.status === 'published');

	let savedContent = $state(contentKey(sections));
	let savedSettings = $state(contentKey($settingsData));
	const contentChanged = $derived(contentKey(sections) !== savedContent);
	const settingsChanged = $derived(contentKey($settingsData) !== savedSettings);
	const unsaved = $derived(contentChanged || settingsChanged);
	let saving = $state(false);

	beforeNavigate(({ cancel, shallow, type }) => {
		if (!unsaved || (shallow && type === 'goto')) return;
		// Closing the tab: the browser asks by itself once cancelled.
		if (type === 'leave' || !confirm(m.builderUnsavedChangesNavigation())) cancel();
	});

	const openHref = $derived(
		data.portal.is_public ? `/trust/${data.portal.public_token}` : `/portal/${data.portal.id}`
	);

	// The names of controls come from internal records: the author confirms the new ones.
	let confirmingControls = $state<{ names: string[]; answer: (ok: boolean) => void } | null>(null);
	function confirmControls(names: string[]) {
		return new Promise<boolean>((resolve) => {
			confirmingControls = {
				names,
				answer: (ok) => {
					confirmingControls = null;
					resolve(ok);
				}
			};
		});
	}

	async function save(status?: 'draft' | 'published') {
		const unpublishing = status === 'draft';
		const goesLive = status === 'published' || (published && contentChanged);
		if (!unpublishing && goesLive && incompleteTiles) return showIncomplete();
		if (
			!unpublishing &&
			(published || status) &&
			$settingsData.is_public &&
			$settingsData.enabled
		) {
			const live = published && data.portal.is_public && data.portal.enabled;
			const names = newControlNames(live ? (data.portal.content?.sections ?? []) : [], sections);
			if (names.length && !(await confirmControls(names))) return;
		}
		const sentContent = contentKey(sections);
		const sentSettings = contentKey($settingsData);
		// Taking a portal offline never waits for, nor saves, edits in progress.
		const body: Record<string, unknown> = status ? { status } : {};
		if (!unpublishing && contentChanged) body.content = { sections };
		if (!unpublishing && settingsChanged) body.settings = $settingsData;
		const fd = new FormData();
		fd.append('payload', JSON.stringify(body));
		saving = true;
		try {
			const res = await fetch('?/save', { method: 'POST', body: fd });
			const result: any = deserialize(await res.text());
			if (result.type !== 'success') return failedToast(toast, result.data?.error);
			if (body.content) savedContent = sentContent;
			if (body.settings) savedSettings = sentSettings;
			showIssues = false;
			await invalidateAll();
			if (!status) return savedToast(toast);
			toast.trigger({
				message: unpublishing ? m.portalNowUnpublished() : m.portalNowPublished(),
				background: 'preset-filled-success-500',
				...(!unpublishing &&
					data.portal.enabled && {
						action: { label: m.open(), response: () => window.open(openHref, '_blank', 'noopener') }
					})
			});
		} catch {
			failedToast(toast, undefined);
		} finally {
			saving = false;
		}
	}

	// Items are folded to one line each until they are opened.
	const openItems = new SvelteSet<unknown>();
	const foldedGroups = new SvelteSet<unknown>();
	const toggle = (set: SvelteSet<unknown>, entry: unknown) => {
		if (!set.delete(entry)) set.add(entry);
	};
	const itemCount = $derived(sections.reduce((n, s) => n + s.items.length, 0));
	function expandAll() {
		foldedGroups.clear();
		for (const s of sections) for (const i of s.items) openItems.add(i);
	}
	function collapseAll() {
		openItems.clear();
		for (const s of sections) foldedGroups.add(s);
	}
	async function reveal(id: string, focus = false) {
		const active = document.activeElement as HTMLElement | null;
		await tick();
		const el = document.getElementById(id);
		el?.scrollIntoView({ block: 'nearest' });
		if (focus)
			el?.querySelector<HTMLInputElement>('input:not([type=hidden])')?.focus({
				preventScroll: true
			});
		// Moving an entry takes the focus away from the button just pressed.
		else active?.focus({ preventScroll: true });
	}
	async function chooseSection() {
		choosing = !choosing;
		if (!choosing) return;
		await tick();
		document.querySelector<HTMLElement>('#section-starter button')?.focus();
	}
	function showIncomplete() {
		view = 'edit';
		showIssues = true;
		let first = '';
		sections.forEach((s, si) =>
			s.items.forEach((item, ii) => {
				if (tileMissingField(item) === null) return;
				foldedGroups.delete(s);
				openItems.add(item);
				first ||= `item-${si}-${ii}`;
			})
		);
		reveal(first);
	}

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

	// Preview enrichment: graft the captured snapshot and the file details onto their tiles
	// (the live /trust page is enriched server-side).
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
								token: s.show_requirements ? s.public_token : null
							}
						};
				}
				const doc =
					it.kind === 'certificationDocument' && it.target.dest === 'document'
						? docs.find((d) => d.token === it.target.token)
						: undefined;
				if (doc) {
					const onRequest = doc.access_mode !== 'public';
					return {
						...it,
						target: onRequest ? { ...it.target, token: undefined } : it.target,
						document: {
							size: doc.size,
							extension: doc.filename?.includes('.') ? doc.filename.split('.').pop() : '',
							version: doc.source?.version,
							...(onRequest && { access: doc.access_mode, request_id: doc.id })
						}
					};
				}
				return it;
			})
		}))
	);

	// Trust centers pick what a new group shows; internal portals start from an empty one.
	let choosing = $state(false);
	function addSection() {
		choosing = false;
		sections.push({ title: '', description: '', layout: '', items: [] });
		reveal(`group-${sections.length - 1}`, true);
	}
	function startWith({ kind, icon, title, target }: Starter) {
		choosing = false;
		if (kind === 'control') return chooseControls();
		if (kind === 'subprocessor' && newSubprocessors.length) return importSubprocessors();
		sections.push({ title: title(), description: '', layout: '', items: [] });
		pushItem(sections.length - 1, { icon, kind, target: { ...target } });
	}
	function pushItem(si: number, start: Pick<Item, 'icon' | 'kind' | 'target'>) {
		const items = sections[si].items;
		items.push({ title: '', description: '', ...start });
		openItems.add(items[items.length - 1]);
		reveal(`item-${si}-${items.length - 1}`, true);
	}
	const undoable = (name: string, undo: () => void) =>
		toast.trigger({
			message: m.itemRemoved({ name }),
			timeout: 10000,
			action: { label: m.undo(), response: undo }
		});
	function removeSection(i: number) {
		const [section] = sections.splice(i, 1);
		undoable(section.title || m.group(), () => sections.splice(i, 0, section));
	}
	function moveSection(i: number, dir: -1 | 1) {
		const j = i + dir;
		if (j < 0 || j >= sections.length) return;
		[sections[i], sections[j]] = [sections[j], sections[i]];
		reveal(`group-${j}`);
	}
	function addItem(si: number) {
		// Groups mostly hold one sort of item: the next one starts like the last.
		const last = sections[si].items.at(-1);
		pushItem(si, {
			icon: last?.icon ?? 'fa-star',
			kind: last?.kind ?? (KINDS[0] as Item['kind']),
			target: last?.target.dest ? { dest: last.target.dest } : {}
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
		toast.trigger({ message: m.subprocessorsAdded({ count: items.length }) });
		const si = sections.findIndex((s) => s.items.some(isSubprocessor));
		foldedGroups.delete(sections[si]);
		reveal(`group-${si}`);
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
		const { items } = sections[si];
		const [item] = items.splice(ii, 1);
		undoable(item.title || KIND_LABELS[item.kind] || item.kind, () => items.splice(ii, 0, item));
	}
	function moveItem(si: number, ii: number, dir: -1 | 1) {
		const items = sections[si].items;
		const j = ii + dir;
		if (j < 0 || j >= items.length) return;
		[items[ii], items[j]] = [items[j], items[ii]];
		reveal(`item-${si}-${j}`);
	}
	function moveItemToGroup(si: number, ii: number, targetSi: number) {
		if (targetSi === si) return;
		const [item] = sections[si].items.splice(ii, 1);
		sections[targetSi].items.push(item);
	}
</script>

<div class="space-y-6 pb-20">
	<div class="flex flex-wrap items-center gap-x-2 gap-y-3">
		<a href="/portal-editor" class="btn-icon btn-sm {NEUTRAL} shrink-0" aria-label={m.back()}>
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
				? 'bg-success-500/15 text-success-800 dark:text-success-300'
				: 'bg-surface-200-800 text-surface-500'}">{safeTranslate(data.portal.status)}</span
		>
		<div class="ml-auto flex items-center gap-2">
			<div
				class="flex items-center gap-1 rounded-lg border border-surface-300-700 bg-white p-1 shadow-sm dark:bg-surface-950"
			>
				<button
					class="btn btn-sm {view === 'edit'
						? 'preset-filled-primary-500'
						: 'text-surface-800-200 hover:bg-primary-500/10'}"
					onclick={() => (view = 'edit')}><i class="fa-solid fa-pen mr-1"></i>{m.edit()}</button
				>
				<button
					class="btn btn-sm {view === 'preview'
						? 'preset-filled-primary-500'
						: 'text-surface-800-200 hover:bg-primary-500/10'}"
					onclick={() => (view = 'preview')}
					><i class="fa-solid fa-eye mr-1"></i>{m.preview()}</button
				>
				<button
					class="btn btn-sm {view === 'settings'
						? 'preset-filled-primary-500'
						: 'text-surface-800-200 hover:bg-primary-500/10'}"
					onclick={() => (view = 'settings')}
					><i class="fa-solid fa-sliders mr-1"></i>{m.settings()}</button
				>
			</div>
			<div class="h-6 w-px bg-surface-300-700"></div>
			{#if published && data.portal.enabled}
				<a
					href={openHref}
					target="_blank"
					rel="noopener"
					class="btn-icon btn-sm {NEUTRAL}"
					title={m.openPortal()}
					aria-label={m.openPortal()}><i class="fa-solid fa-arrow-up-right-from-square"></i></a
				>
			{/if}
			<form
				method="POST"
				action="?/duplicate"
				use:enhance={() =>
					({ result, update }) => {
						// The copy opens in this same page: a full load, or it would keep this
						// portal's name and groups.
						if (result.type === 'redirect') window.location.href = result.location;
						else update({ navigate: false });
					}}
			>
				<button
					class="btn-icon btn-sm {NEUTRAL}"
					disabled={unsaved}
					aria-label={m.duplicate()}
					title={unsaved ? m.duplicateNeedsSave() : m.duplicate()}
					><i class="fa-solid fa-copy"></i></button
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
		{#if itemCount > 1}
			<div class="flex justify-end gap-2">
				<button onclick={expandAll} class="btn btn-sm {NEUTRAL}">{m.expandAll()}</button>
				<button onclick={collapseAll} class="btn btn-sm {NEUTRAL}">{m.collapseAll()}</button>
			</div>
		{/if}
		{#each sections as section, si (section)}
			<SectionEditor
				folded={foldedGroups.has(section)}
				{openItems}
				onToggle={() => toggle(foldedGroups, section)}
				onToggleItem={(item) => toggle(openItems, item)}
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

		{#if data.portal.is_public && (choosing || !sections.length)}
			<SectionStarter onpick={startWith} onblank={addSection} />
		{:else if !sections.length}
			<p class="text-sm text-surface-600-400">{m.portalEmptyInternal()}</p>
		{/if}
		{#if !data.portal.is_public || sections.length}
			<button
				onclick={() => (data.portal.is_public ? chooseSection() : addSection())}
				aria-expanded={data.portal.is_public ? choosing : undefined}
				class="btn {NEUTRAL}"
			>
				<i class="fa-solid {choosing ? 'fa-minus' : 'fa-plus'} mr-1"></i>{m.addGroup()}
			</button>
		{/if}
		{#if data.portal.is_public && sections.length}
			<button onclick={chooseControls} class="btn {NEUTRAL}">
				<i class="fa-solid fa-shield-halved mr-1"></i>{m.chooseControls()}
			</button>
		{/if}
		{#if data.portal.is_public && sections.length && newSubprocessors.length}
			<button
				onclick={importSubprocessors}
				class="btn {NEUTRAL}"
				title={m.importSubprocessorsHelp()}
			>
				<i class="fa-solid fa-file-import mr-1"></i>{m.importSubprocessors({
					count: newSubprocessors.length
				})}
			</button>
		{/if}
	{:else if view === 'preview'}
		{#if data.portal.is_public}
			<!-- The visitor's page, with the edits in progress. Its links lead nowhere from here. -->
			<div
				role="presentation"
				class="overflow-hidden rounded-2xl border border-surface-200-800"
				onclickcapture={(e) => {
					if ((e.target as Element).closest('a')) e.preventDefault();
				}}
			>
				<TrustPortal
					portal={{
						name,
						branding: $settingsData.branding,
						sections: previewSections,
						access: { available: true }
					}}
					preview
				/>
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
			{published}
			{toast}
		/>
	{/if}
</div>

<!-- Under the sidebar, which can be open or folded. -->
<div
	class="fixed inset-x-0 bottom-0 z-10 flex items-center justify-end gap-3 border-t border-surface-200-800 bg-surface-50-950/90 px-8 py-3 backdrop-blur"
>
	{#if incompleteTiles > 0}
		<button
			type="button"
			onclick={showIncomplete}
			class="text-sm underline-offset-4 hover:underline {showIssues || published
				? 'text-error-600 dark:text-error-400'
				: 'text-surface-600-400'}"
		>
			<i class="fa-solid fa-circle-exclamation mr-1" aria-hidden="true"
			></i>{m.portalItemsToComplete({
				count: incompleteTiles
			})}
		</button>
	{/if}
	{#if unsaved}
		<span class="text-sm text-surface-600-400" role="status">{m.unsavedChanges()}</span>
	{/if}
	{#if published}
		<button class="btn {NEUTRAL}" disabled={saving} onclick={() => save('draft')}
			>{m.unpublish()}</button
		>
	{:else}
		<button
			class="btn {NEUTRAL}"
			disabled={saving || !itemCount}
			title={itemCount ? undefined : m.portalNeedsItem()}
			onclick={() => save('published')}>{unsaved ? m.saveAndPublish() : m.publish()}</button
		>
	{/if}
	<button class="btn preset-filled-primary-500" disabled={saving} onclick={() => save()}>
		<i class="fa-solid fa-floppy-disk mr-1"></i>{m.save()}
	</button>
</div>

{#if confirmingControls}
	{@const { names, answer } = confirmingControls}
	<Overlay onclose={() => answer(false)} width="max-w-lg">
		<h2 class="text-lg font-bold">{m.controlsBecomePublic()}</h2>
		<p class="text-sm text-surface-600-400">{m.controlsBecomePublicHelp()}</p>
		<ul class="max-h-72 list-disc space-y-1 overflow-y-auto pl-5 text-sm font-semibold">
			{#each names as name (name)}<li class="break-words">{name}</li>{/each}
		</ul>
		<div class="flex justify-end gap-2">
			<button class="btn {NEUTRAL}" onclick={() => answer(false)}>{m.cancel()}</button>
			<button class="btn preset-filled-primary-500" onclick={() => answer(true)}
				>{m.confirm()}</button
			>
		</div>
	</Overlay>
{/if}
