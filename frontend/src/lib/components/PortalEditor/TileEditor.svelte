<script lang="ts">
	import { GHOST, GHOST_DELETE } from './styles.js';
	import { m } from '#paraglide/messages.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import IconPicker from '#lib/components/IconPicker/IconPicker.svelte';
	import VisibilityEditor from '#lib/components/ComplianceAssessment/VisibilityEditor.svelte';
	import AutocompleteSelect from '#lib/components/Forms/AutocompleteSelect.svelte';
	import FolderTreeSelect from '#lib/components/Forms/FolderTreeSelect.svelte';
	import { defaults, superForm } from 'sveltekit-superforms';
	import { zod4 as zod } from 'sveltekit-superforms/adapters';
	import { z } from 'zod';
	import { tileIssue } from './tile-validation';
	import { documentTypesWith } from '#lib/utils/documentTypes.js';

	type Item = {
		id?: string;
		icon: string;
		title: string;
		description: string;
		kind: string;
		target: Record<string, any>;
	};

	let {
		item,
		ctx,
		sections,
		si,
		ii,
		open,
		onToggle,
		onMoveItem,
		onRemoveItem,
		onMoveToGroup,
		onUpload
	}: {
		item: Item;
		ctx: any;
		sections: { title: string }[];
		si: number;
		ii: number;
		open: boolean;
		onToggle: () => void;
		onMoveItem: (dir: -1 | 1) => void;
		onRemoveItem: () => void;
		onMoveToGroup: (targetSi: number) => void;
		onUpload: (item: Item, e: Event) => void;
	} = $props();

	// Both pickers need a SuperForm field; a tile is plain state. Seeded once — the
	// each block is keyed on the item, so an instance stays with its tile.
	// Optional by design: empty domain means the clicker picks, no reviewer means the
	// requester reviews their own. Required would also impose minSelect: 1.
	const tileSchema = z.object({
		folder: z.string().optional(),
		reviewers: z.array(z.string()).optional()
	});
	const tileForm = superForm(
		defaults(
			{ folder: item.target.folder ?? '', reviewers: item.target.reviewers ?? [] },
			zod(tileSchema)
		),
		{
			// Every tile carries one of these; without distinct ids superforms treats them
			// as the same form.
			id: `tile-${crypto.randomUUID()}`,
			dataType: 'json',
			taintedMessage: false,
			validators: zod(tileSchema),
			SPA: true
		}
	);

	// Static options: the loader already fetched every actor, and this renders per tile.
	const actorOptions = $derived(
		(ctx.actors ?? []).map((a: any) => ({
			label: a.name,
			value: a.id,
			infoString: a.type
				? {
						string: safeTranslate(a.type),
						position: 'suffix' as const,
						classes: 'text-surface-400'
					}
				: undefined
		}))
	);

	function toggleIg(refId: string) {
		const list: string[] = item.target.implementation_groups ?? [];
		item.target.implementation_groups = list.includes(refId)
			? list.filter((r) => r !== refId)
			: [...list, refId];
	}

	// Selected keys too, so a tile keeps showing a type no published document uses yet.
	const documentTypes = $derived(
		documentTypesWith([
			...(ctx.documentCatalog ?? []).map((d: any) => d.document_type),
			...(item.target.document_types ?? [])
		])
	);

	function toggleDocType(key: string) {
		const list: string[] = item.target.document_types ?? [];
		item.target.document_types = list.includes(key)
			? list.filter((k) => k !== key)
			: [...list, key];
	}

	const LABEL = 'mb-1 block text-xs font-medium text-surface-600-400';

	function targetField(kind: string) {
		if (kind === 'create') return { key: 'model', label: m.modelUrlName(), ph: 'incidents' };
		if (kind === 'navigate') return { key: 'model', label: m.destination(), ph: '' };
		if (kind === 'metric') return { key: 'value', label: m.value(), ph: '128' };
		if (kind === 'certificationDocument') return { key: '', label: m.proof(), ph: '' };
		if (kind === 'framework') return { key: 'snapshot', label: m.framework(), ph: '' };
		if (kind === 'assessment') return { key: '', label: m.auditSetup(), ph: '' };
		if (kind === 'subprocessor') return { key: '', label: m.purpose(), ph: '' };
		if (kind === 'control') return { key: '', label: m.theme(), ph: '' };
		if (kind === 'update') return { key: '', label: m.date(), ph: '' };
		if (kind === 'quickForm') return { key: '', label: m.quickFormTileSource(), ph: '' };
		return { key: 'url', label: m.url(), ph: kind === 'external' ? 'https://…' : '/incidents' };
	}

	const tf = $derived(targetField(item.kind));
	// An item being written is not an error yet.
	const missing = $derived(tileIssue(item));
	const issue = $derived(open && !ctx.showIssues ? null : missing);
	const sourceWarning = $derived(
		item.kind === 'control' ? ctx.controlWarning(item.target.control) : null
	);
	// What visitors read when the title is left empty.
	const snapshot = $derived(
		item.kind === 'framework'
			? ctx.snapshots.find((s: any) => s.id === item.target.snapshot)
			: undefined
	);
	const fw = $derived(ctx.frameworks.find((f: any) => f.id === item.target.framework));
</script>

<div
	id="item-{si}-{ii}"
	class="scroll-mt-32 scroll-mb-24 {issue ? 'bg-error-500/5 ring-1 ring-error-400 ring-inset' : ''}"
>
	<header class="flex items-center gap-3 px-4 py-2.5 {open ? '' : 'hover:bg-primary-500/5'}">
		<button
			type="button"
			onclick={onToggle}
			aria-expanded={open}
			aria-label="{open ? m.collapse() : m.expand()} {item.title}"
			class="btn-icon btn-sm -mx-2 text-surface-500 hover:text-primary-500"
			><i class="fa-solid fa-chevron-right transition-transform {open ? 'rotate-90' : ''}"
			></i></button
		>
		<IconPicker bind:value={item.icon} showInput={false} />
		<input
			bind:value={item.title}
			placeholder={snapshot?.framework_name ??
				(item.kind === 'text' ? `${m.title()} (${m.optional()})` : m.title())}
			aria-label={m.title()}
			class="min-w-0 grow rounded-md border border-transparent bg-transparent px-2 py-1 text-sm font-semibold hover:border-surface-300-700 focus:border-primary-500 focus:outline-none {snapshot
				? 'placeholder:text-surface-950-50'
				: ''}"
		/>
		{#if !open && (issue || sourceWarning)}
			<button
				type="button"
				onclick={onToggle}
				title={issue ?? sourceWarning}
				class="max-w-56 truncate text-xs {issue
					? 'text-error-600 dark:text-error-400'
					: 'text-warning-900-100'}"
			>
				<i
					class="fa-solid mr-1 {issue ? 'fa-circle-exclamation' : 'fa-triangle-exclamation'}"
					aria-hidden="true"
				></i>{issue ?? sourceWarning}
			</button>
		{/if}
		<select
			bind:value={item.kind}
			aria-label={m.kind()}
			title={m.kind()}
			class="select w-auto rounded-full border-surface-300-700 bg-transparent py-1 pl-3 pr-8 text-xs font-medium"
		>
			{#each ctx.kinds as k}<option value={k}>{ctx.kindLabels[k] ?? k}</option>{/each}
		</select>
		<div class="flex gap-1">
			{#if sections.length > 1}
				<!-- Moving between groups is an action, not a field: the nesting already shows the group. -->
				<details
					class="relative"
					onfocusout={(e) => {
						if (!e.currentTarget.contains(e.relatedTarget as Node)) e.currentTarget.open = false;
					}}
				>
					<summary
						class="btn-icon btn-sm cursor-pointer text-surface-600-400 hover:preset-tonal list-none [&::-webkit-details-marker]:hidden"
						aria-label={m.moveToGroup()}
						title={m.moveToGroup()}><i class="fa-solid fa-arrow-right-arrow-left"></i></summary
					>
					<div
						class="absolute right-0 z-20 mt-1 min-w-48 rounded-lg border border-surface-200-800 bg-white p-1 shadow-lg dark:bg-surface-900"
					>
						<p class="px-2 py-1 text-xs font-medium text-surface-500">{m.moveToGroup()}</p>
						{#each sections as s, gi}
							{#if gi !== si}
								<button
									onclick={() => onMoveToGroup(gi)}
									class="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-surface-100-900"
								>
									<i class="fa-solid fa-layer-group text-xs text-surface-400"></i>
									{s.title || `${m.group()} ${gi + 1}`}
								</button>
							{/if}
						{/each}
					</div>
				</details>
			{/if}
			<button onclick={() => onMoveItem(-1)} class={GHOST} aria-label={m.moveItemUp()}
				><i class="fa-solid fa-chevron-up"></i></button
			>
			<button onclick={() => onMoveItem(1)} class={GHOST} aria-label={m.moveItemDown()}
				><i class="fa-solid fa-chevron-down"></i></button
			>
			<button onclick={onRemoveItem} class={GHOST_DELETE} aria-label={m.delete()}
				><i class="fa-solid fa-trash"></i></button
			>
		</div>
	</header>

	<div class="grid gap-4 px-6 pt-1 pb-6" hidden={!open}>
		<div class="min-w-0" hidden={item.kind === 'question' || item.kind === 'text'}>
			<span class={LABEL}>{tf.label}</span>
			{#if item.kind === 'question' || item.kind === 'text'}
				<!-- The title and the description say it all. -->
			{:else if item.kind === 'subprocessor'}
				<input
					bind:value={item.target.purpose}
					maxlength="500"
					aria-label={m.purpose()}
					class="input rounded-md text-sm"
				/>
				<div class="mt-3 grid gap-3 sm:grid-cols-2">
					<label>
						<span class={LABEL}>{m.processingLocation()}</span>
						<input
							bind:value={item.target.location}
							maxlength="200"
							class="input rounded-md text-sm"
						/>
					</label>
					<label>
						<span class={LABEL}>{m.url()}</span>
						<input
							bind:value={item.target.url}
							type="url"
							placeholder="https://..."
							class="input rounded-md text-sm"
						/>
					</label>
				</div>
			{:else if item.kind === 'control'}
				<input
					bind:value={item.target.theme}
					maxlength="100"
					list="portal-control-themes"
					aria-label={m.theme()}
					class="input rounded-md text-sm"
				/>
				{#if sourceWarning}
					<p class="mt-2 text-sm text-warning-900-100">
						<i class="fa-solid fa-triangle-exclamation mr-1" aria-hidden="true"></i>{sourceWarning}
					</p>
				{/if}
			{:else if item.kind === 'update'}
				<input
					type="date"
					bind:value={item.target.date}
					aria-label={m.date()}
					class="input w-auto rounded-md text-sm"
				/>
			{:else if item.kind === 'create'}
				<select bind:value={item.target.model} class="select rounded-md text-sm">
					<option value="">—</option>
					{#each ctx.modelOptions as o}<option value={o.value}>{o.label}</option>{/each}
				</select>
			{:else if item.kind === 'navigate'}
				<select bind:value={item.target.model} required class="select rounded-md text-sm">
					<optgroup label={m.models()}>
						{#each ctx.modelOptions as o}<option value={o.value}>{o.label}</option>{/each}
					</optgroup>
					<optgroup label={m.pages()}>
						{#each ctx.pageDestinations as p}<option value={p.value}>{p.label}</option>{/each}
					</optgroup>
				</select>
				{#if item.target.model === 'documents'}
					<label class="mt-3 block">
						<span class={LABEL}>{m.document()}</span>
						<select bind:value={item.target.document} class="select rounded-md text-sm">
							<option value={undefined}>{m.documentTileLibraryOption()}</option>
							{#each documentTypes as t}
								{@const docs = ctx.documentCatalog.filter((d: any) => d.document_type === t.key)}
								{#if docs.length}
									<optgroup label={t.label()}>
										{#each docs as d}<option value={d.id}
												>{d.ref_id ? `${d.ref_id} · ` : ''}{d.name}</option
											>{/each}
									</optgroup>
								{/if}
							{/each}
						</select>
					</label>
				{/if}
				{#if item.target.model === 'documents' && !item.target.document}
					<fieldset class="mt-3">
						<legend class={LABEL}>{m.documentTypesFilter()}</legend>
						<div class="flex flex-wrap gap-1.5">
							{#each documentTypes as t}
								{@const on = (item.target.document_types ?? []).includes(t.key)}
								<button
									type="button"
									aria-pressed={on}
									onclick={() => toggleDocType(t.key)}
									class="inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors {on
										? 'border-primary-500 bg-primary-500 text-white'
										: 'border-surface-300-700 text-surface-700-300 hover:border-primary-400 hover:text-primary-500'}"
								>
									<i class="fa-solid {t.icon} text-[10px]"></i>{t.label()}
								</button>
							{/each}
						</div>
						<p class="mt-1.5 text-xs text-surface-500">{m.documentTypesFilterHint()}</p>
					</fieldset>
				{/if}
			{:else if item.kind === 'certificationDocument'}
				<div class="flex flex-wrap items-center gap-2">
					<select
						bind:value={item.target.dest}
						aria-label={m.proof()}
						class="select w-auto rounded-md text-sm"
					>
						<option value="link">{m.link()}</option>
						<option value="document">{m.file()}</option>
					</select>
					{#if item.target.dest === 'document'}
						<select
							bind:value={item.target.token}
							aria-label={m.file()}
							class="select w-auto min-w-0 grow rounded-md text-sm"
						>
							<option value="">—</option>
							{#each ctx.docs as d}<option value={d.token}
									>{d.name}{d.access_mode && d.access_mode !== 'public'
										? ` (${m.onRequest()})`
										: ''}</option
								>{/each}
						</select>
						<label class="btn btn-sm preset-tonal cursor-pointer focus-within:ring-2">
							<i class="fa-solid fa-upload mr-1" aria-hidden="true"></i>{m.uploadNewFile()}
							<input type="file" class="sr-only" onchange={(e) => onUpload(item, e)} />
						</label>
					{:else}
						<input
							bind:value={item.target.url}
							aria-label={m.url()}
							placeholder="https://..."
							class="input w-auto min-w-0 grow rounded-md text-sm"
						/>
					{/if}
				</div>
				<div class="mt-3 grid gap-3 sm:grid-cols-2">
					<label>
						<span class={LABEL}>{m.validFrom()}</span>
						<input
							type="date"
							bind:value={item.target.valid_from}
							class="input rounded-md text-sm"
						/>
					</label>
					<label>
						<span class={LABEL}>{m.validUntil()}</span>
						<input
							type="date"
							bind:value={item.target.valid_until}
							class="input rounded-md text-sm"
						/>
					</label>
				</div>
			{:else if item.kind === 'framework'}
				<select bind:value={item.target.snapshot} class="select rounded-md text-sm">
					<option value="">—</option>
					{#each ctx.snapshots as s}<option value={s.id}
							>{s.name}{s.framework_name && s.framework_name !== s.name
								? ` (${s.framework_name})`
								: ''}</option
						>{/each}
				</select>
				{#if !ctx.snapshots.length}
					<p class="mt-2 text-sm">
						{m.noSnapshotToChoose()}
						<a href="/portal-editor/snapshots" class="text-primary-600-400 underline"
							>{m.frameworkSnapshots()}</a
						>
					</p>
				{/if}
			{:else if item.kind === 'metric'}
				<select bind:value={item.target.source} class="select rounded-md text-sm">
					{#each ctx.metricSources as src}<option value={src.value}>{src.label}</option>{/each}
				</select>
				{#if !item.target.source}
					<input
						bind:value={item.target.value}
						placeholder="128"
						class="input mt-1 rounded-md text-sm"
					/>
				{/if}
			{:else if item.kind === 'quickForm'}
				<select bind:value={item.target.publication} class="select rounded-md text-sm">
					<option value="">⟡ {m.quickFormTileNoPublication()}</option>
					<optgroup label={m.quickFormPublications()}>
						{#each ctx.publications as p}<option value={p.id}>{p.name}</option>{/each}
					</optgroup>
				</select>
				{#if !item.target.publication}
					<select
						bind:value={item.target.quick_form}
						required
						class="select mt-1 rounded-md text-sm"
					>
						<option value="">{m.quickFormTileSelectForm()}</option>
						{#each ctx.quickForms as f}<option value={f.id}>{f.name}</option>{/each}
					</select>
					<p class="mt-1 text-[10px] font-normal text-amber-600 dark:text-amber-400">
						<i class="fa-solid fa-triangle-exclamation mr-1"></i>{m.quickFormTileInlineHint()}
					</p>
				{/if}
			{:else if item.kind === 'assessment'}
				<select bind:value={item.target.framework} required class="select rounded-md text-sm">
					<option value="">{m.framework()}…</option>
					{#each ctx.frameworks as f}<option value={f.id}>{f.name}</option>{/each}
				</select>
				<div class="mt-1 flex gap-1">
					<select bind:value={item.target.mode} class="select grow rounded-md text-sm">
						<option value="full">{m.fullAudit()}</option>
						<option value="auditee">{m.auditeeMode()}</option>
					</select>
				</div>
				{#if fw && fw.implementation_groups_definition.length}
					<div class="mt-1 flex flex-wrap gap-x-3 gap-y-1">
						{#each fw.implementation_groups_definition as ig}
							<label class="flex items-center gap-1 text-[10px] text-surface-600-400">
								<input
									type="checkbox"
									class="checkbox"
									checked={(item.target.implementation_groups ?? []).includes(ig.ref_id)}
									onchange={() => toggleIg(ig.ref_id)}
								/>
								{ig.name ?? ig.ref_id}
							</label>
						{/each}
					</div>
				{/if}
			{:else}
				<input
					bind:value={item.target[tf.key]}
					placeholder={tf.ph}
					class="input rounded-md text-sm"
				/>
			{/if}
		</div>
		{#if issue}
			<p class="text-xs text-error-600 dark:text-error-400">
				<i class="fa-solid fa-circle-exclamation mr-1"></i>{issue}
			</p>
		{/if}
		<!-- The subprocessor table has no room for it. -->
		{#if item.kind !== 'subprocessor'}
			<label>
				<span class={LABEL}
					>{item.kind === 'question'
						? m.answerMarkdown()
						: item.kind === 'text'
							? m.textMarkdown()
							: m.descriptionMarkdown()}</span
				>
				<textarea
					bind:value={item.description}
					rows={item.kind === 'text' ? 8 : item.kind === 'question' ? 4 : 2}
					class="textarea w-full rounded-md text-sm"
				></textarea>
			</label>
		{/if}
		{#if item.kind === 'quickForm' && item.target.publication}
			<div class="border-t border-surface-200-800 pt-2">
				<p class="text-[10px] text-surface-400">{m.quickFormTilePublicationHint()}</p>
			</div>
		{/if}
		{#if item.kind === 'quickForm' && !item.target.publication}
			<div class="space-y-2 border-t border-surface-200-800 pt-2">
				<FolderTreeSelect
					form={tileForm}
					field="folder"
					nullable
					label={m.domain()}
					helpText={m.portalTileDomainHint()}
					onChange={(v) => (item.target.folder = v ?? '')}
				/>
				<label class="flex items-center gap-2 text-[10px] text-surface-600-400">
					<input type="checkbox" class="checkbox" bind:checked={item.target.user_names} />
					{m.letUserNameResponse()}
				</label>
				<label class="flex items-center gap-2 text-[10px] text-surface-600-400">
					<input
						type="checkbox"
						class="checkbox"
						bind:checked={item.target.allow_multiple_drafts}
					/>
					{m.quickFormAllowMultipleDrafts()}
				</label>
				<AutocompleteSelect
					form={tileForm}
					field="reviewers"
					multiple
					options={actorOptions}
					translateOptions={false}
					label={m.reviewers()}
					helpText={m.quickFormTileReviewersHint()}
					onChange={(v) => (item.target.reviewers = v ?? [])}
				/>
			</div>
		{/if}
		{#if item.kind === 'assessment'}
			<div class="space-y-2 border-t border-surface-200-800 pt-2">
				<FolderTreeSelect
					form={tileForm}
					field="folder"
					nullable
					label={m.domain()}
					helpText={m.portalTileDomainHint()}
					onChange={(v) => (item.target.folder = v ?? '')}
				/>
				<label class="flex items-center gap-2 text-[10px] text-surface-600-400">
					<input type="checkbox" class="checkbox" bind:checked={item.target.user_names} />
					{m.letUserNameAudit()}
				</label>
				<details class="text-[10px]">
					<summary class="cursor-pointer text-surface-500">{m.answeringVisibility()}</summary>
					<div class="mt-2">
						<VisibilityEditor
							value={item.target.field_visibility}
							frameworkDefaults={fw?.effective_field_visibility ?? null}
							onChange={(next) => (item.target.field_visibility = next)}
						/>
					</div>
				</details>
			</div>
		{/if}
	</div>
</div>
