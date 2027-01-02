<script lang="ts">
	/**
	 * The domains list as a tree: one row per folder, indented under its parent.
	 * The hierarchy comes from `org_tree` (which also keeps the unreadable ancestors
	 * needed to connect the rest), the columns from the regular folder list.
	 */
	import { onMount, untrack, type Snippet } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import { page } from '$app/state';
	import type { SuperValidated } from 'sveltekit-superforms';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import TableRowActions from '#lib/components/TableRowActions/TableRowActions.svelte';
	import { goto } from '#lib/utils/breadcrumbs.js';
	import { logicalKey } from '#lib/utils/direction.js';
	import type { ModelMapEntry } from '#lib/utils/crud.js';
	import {
		allNodes,
		buildDomainTree,
		initiallyExpanded,
		searchDomainTree,
		visibleRows,
		type DomainTreeNode,
		type OrgTreeFolder
	} from '#lib/utils/domain-tree.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { fetchAllPages } from '#lib/utils/pagination.js';
	import type { FormDataShape } from '#lib/utils/schemas.js';
	import { m } from '#paraglide/messages.js';

	interface Props {
		model: ModelMapEntry;
		deleteForm?: SuperValidated<FormDataShape> | null;
		/** Rendered at the end of the header: view switch, add button. */
		toolbar?: Snippet;
	}

	let { model, deleteForm = null, toolbar }: Props = $props();

	type FolderDetails = Record<string, any>;

	let root = $state<DomainTreeNode | null>(null);
	let details = $state<Map<string, FolderDetails>>(new Map());
	let loading = $state(true);
	let loadFailed = $state(false);
	// On by default, like the list, which shows third-party workspaces among the domains.
	let includeEnclaves = $state(true);
	let query = $state('');
	let activeId = $state<string | null>(null);
	let tbodyEl: HTMLTableSectionElement | undefined = $state();
	const expanded = new SvelteSet<string>();

	let latestLoad = 0;
	let firstLoadDone = false;
	// The workspace option was ticked and no load has shown the result yet. Whichever
	// load succeeds next opens the path to each workspace: this one, a retry, or the
	// refresh that superseded it.
	let revealPending = false;

	async function load() {
		const request = ++latestLoad;
		const enclaves = includeEnclaves;
		try {
			const [treeResponse, folders] = await Promise.all([
				fetch(
					`/folders/org_tree/?include_perimeters=false&with_counts=true&include_enclaves=${enclaves}`
				),
				fetchAllPages<FolderDetails>(
					fetch,
					`/folders?content_type=DO&content_type=GL&content_type=PE${enclaves ? '&content_type=EN' : ''}`
				)
			]);
			if (!treeResponse.ok) throw new Error(`org_tree: ${treeResponse.status}`);
			const tree: OrgTreeFolder = await treeResponse.json();
			if (request !== latestLoad) return; // a newer load superseded this one
			details = new Map(folders.map((folder) => [folder.id, folder]));
			root = buildDomainTree(tree, { rootViewable: details.has(tree.uuid) });
			loadFailed = false;
			if (!firstLoadDone) {
				firstLoadDone = true;
				for (const id of initiallyExpanded(root)) expanded.add(id);
			}
			// Switched on to see them: open the path to each workspace.
			if (revealPending) {
				revealPending = false;
				const byId = new Map(allNodes(root).map((node) => [node.id, node]));
				for (const node of byId.values()) {
					if (node.contentType !== 'EN') continue;
					for (let id = node.parentId; id; id = byId.get(id)?.parentId ?? null) expanded.add(id);
				}
			}
		} catch (error) {
			if (request !== latestLoad) return;
			console.error('DomainTreeTable: failed to load the domain tree', error);
			loadFailed = true;
		} finally {
			if (request === latestLoad) loading = false;
		}
	}

	onMount(() => void load());

	// Refetch when the page reloads its data: a domain was created, edited or deleted.
	let pageDataSeen = false;
	$effect(() => {
		page.data;
		if (!pageDataSeen) return void (pageDataSeen = true);
		untrack(() => void load());
	});

	const textOf = (node: DomainTreeNode) => {
		const folder = details.get(node.id);
		const labels = (folder?.filtering_labels ?? []).map((label: any) => label?.str ?? '');
		return [node.name, folder?.ref_id, folder?.description, ...labels].filter(Boolean).join(' ');
	};

	const search = $derived(searchDomainTree(root, query, textOf));
	const rows = $derived(visibleRows(root, expanded, search));
	const nodes = $derived(allNodes(root));
	// Counted: the folders the user can read, the root included, as it is a row that a
	// search can match. An unreadable ancestor is only there to place the others.
	const countedIds = $derived(
		new Set(nodes.filter((node) => node.viewable).map((node) => node.id))
	);
	const folderCount = $derived(countedIds.size);
	const matchCount = $derived(
		search ? [...search.matches].filter((id) => countedIds.has(id)).length : 0
	);

	// The row Tab lands on: the focused one while visible, else the first, so collapsing
	// or searching never leaves the tree without a tab stop.
	const tabStopId = $derived(
		rows.some((row) => row.id === activeId) ? activeId : (rows[0]?.id ?? null)
	);

	const isOpen = (node: DomainTreeNode) => Boolean(search) || expanded.has(node.id);

	function toggle(node: DomainTreeNode) {
		if (search || !node.children.length) return; // a search shows its own paths
		if (expanded.has(node.id)) expanded.delete(node.id);
		else expanded.add(node.id);
	}

	function expandAll() {
		for (const node of nodes) if (node.children.length) expanded.add(node.id);
	}

	function collapseAll() {
		expanded.clear();
		if (root) expanded.add(root.id); // the top-level domains stay in sight
	}

	const focusRow = (index: number) =>
		tbodyEl?.querySelectorAll<HTMLTableRowElement>('tr[data-node-id]')[index]?.focus();

	function onRowKeydown(event: KeyboardEvent, node: DomainTreeNode, index: number) {
		if (event.target !== event.currentTarget) return; // typed in a control of the row
		if (event.metaKey || event.ctrlKey || event.altKey) return;
		switch (logicalKey(event.key)) {
			case 'ArrowDown':
				focusRow(index + 1);
				break;
			case 'ArrowUp':
				focusRow(index - 1);
				break;
			case 'Home':
				focusRow(0);
				break;
			case 'End':
				focusRow(rows.length - 1);
				break;
			case 'ArrowRight':
				if (!node.children.length) return;
				// A search can show a domain without its children: the next row is then not one.
				if (isOpen(node) && rows[index + 1]?.parentId === node.id) focusRow(index + 1);
				else toggle(node);
				break;
			case 'ArrowLeft':
				if (node.children.length && expanded.has(node.id) && !search) toggle(node);
				else if (node.parentId) focusRow(rows.findIndex((row) => row.id === node.parentId));
				break;
			case 'Enter':
				if (!node.viewable) return;
				goto(`/folders/${node.id}`, { label: node.name, breadcrumbAction: 'push' });
				break;
			default:
				return;
		}
		event.preventDefault();
	}

	function iconOf(node: DomainTreeNode): string {
		if (!node.viewable) return 'fa-lock';
		if (node.contentType === 'GL') return 'fa-globe';
		if (node.contentType === 'EN') return 'fa-handshake';
		if (node.contentType === 'PE') return 'fa-user';
		return node.children.length && isOpen(node) ? 'fa-folder-open' : 'fa-folder';
	}

	const COLUMN_COUNT = 6;
</script>

<div class="card w-full bg-surface-50-950" data-testid="domain-tree">
	<header class="flex items-center justify-between gap-2 px-2 h-16">
		<div class="flex items-center gap-1 shrink-0">
			<button
				type="button"
				class="btn btn-sm preset-tonal-surface h-9"
				onclick={expandAll}
				disabled={Boolean(search)}
				title={m.expandAll()}
				aria-label={m.expandAll()}
				data-testid="domain-tree-expand-all"
			>
				<i class="fa-solid fa-angles-down"></i>
			</button>
			<button
				type="button"
				class="btn btn-sm preset-tonal-surface h-9"
				onclick={collapseAll}
				disabled={Boolean(search)}
				title={m.collapseAll()}
				aria-label={m.collapseAll()}
				data-testid="domain-tree-collapse-all"
			>
				<i class="fa-solid fa-angles-up"></i>
			</button>
		</div>
		<input
			class="input bg-surface-50-950 max-w-2xl min-w-32 flex-1"
			placeholder={m.searchPlaceholder()}
			aria-label={m.searchPlaceholder()}
			data-testid="search-input"
			type="search"
			bind:value={query}
		/>
		<label class="flex items-center gap-2 text-sm cursor-pointer leading-tight">
			<input
				type="checkbox"
				class="checkbox"
				bind:checked={includeEnclaves}
				onchange={() => {
					revealPending = includeEnclaves;
					void load();
				}}
				data-testid="domain-tree-include-enclaves"
			/>
			{m.includeEnclaves()}
		</label>
		<div class="flex space-x-2 items-center shrink-0">
			{@render toolbar?.()}
		</div>
	</header>

	<div class="overflow-x-auto">
		<!-- A treegrid is the ARIA pattern for a table whose rows expand; rows take the keys. -->
		<!-- svelte-ignore a11y_no_noninteractive_element_to_interactive_role -->
		<table
			class="table caption-bottom [&>tbody>tr>td]:py-1.5"
			role="treegrid"
			aria-label={m.domains()}
		>
			<thead class="table-head">
				<tr>
					<th class="bg-surface-50-950 text-surface-700-300">{m.name()}</th>
					<th class="bg-surface-50-950 text-surface-700-300">{m.refId()}</th>
					<th class="bg-surface-50-950 text-surface-700-300">{m.description()}</th>
					<th class="bg-surface-50-950 text-surface-700-300">{m.labels()}</th>
					<th class="bg-surface-50-950 text-surface-700-300 text-end">{m.domainTreeObjects()}</th>
					<th class="bg-surface-50-950 text-surface-700-300"></th>
				</tr>
			</thead>
			<tbody class="w-full border-b border-b-surface-100-900 bg-surface-50-950" bind:this={tbodyEl}>
				{#if loading && !root}
					{#each { length: 6 } as _, index}
						<tr data-testid="row-skeleton">
							<td colspan={COLUMN_COUNT}>
								<div
									class="h-4 rounded bg-surface-200-800 animate-pulse"
									style="margin-inline-start: {Math.min(index, 2) * 1.25}rem; width: {40 -
										index * 4}%"
								></div>
							</td>
						</tr>
					{/each}
				{:else}
					{#each rows as node, index (node.id)}
						{@const folder = details.get(node.id)}
						{@const hasChildren = node.children.length > 0}
						{@const open = isOpen(node)}
						{@const dimmed = Boolean(search) && !search?.matches.has(node.id)}
						{@const labels = (folder?.filtering_labels ?? []).filter((label: any) => label?.str)}
						{@const below = node.subtreeCount - (node.ownCount ?? 0)}
						<tr
							aria-level={node.depth + 1}
							aria-expanded={hasChildren ? open : undefined}
							data-node-id={node.id}
							data-testid="domain-tree-row"
							tabindex={tabStopId === node.id ? 0 : -1}
							onfocus={() => (activeId = node.id)}
							onkeydown={(event) => onRowKeydown(event, node, index)}
							class="group hover:bg-surface-200-800 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-primary-500"
						>
							<!-- max-w-0 with a width: the cell keeps its share and truncates the name. -->
							<td class="py-0! w-1/3 min-w-56 max-w-0" role="gridcell">
								<div class="flex items-stretch min-h-9 min-w-0">
									{#each { length: node.depth } as _}
										<span class="w-6 shrink-0 flex justify-center" aria-hidden="true">
											<span class="w-px bg-surface-200-800"></span>
										</span>
									{/each}
									<div class="flex items-center gap-2 py-1 min-w-0" class:opacity-50={dimmed}>
										{#if hasChildren}
											<button
												type="button"
												class="w-6 h-6 shrink-0 inline-flex items-center justify-center rounded text-surface-600-400 hover:bg-surface-300-700 disabled:opacity-40"
												aria-label={open ? m.collapse() : m.expand()}
												disabled={Boolean(search)}
												tabindex={-1}
												onclick={() => toggle(node)}
												data-testid="domain-tree-toggle"
											>
												<i
													class="fa-solid fa-chevron-right text-xs transition-transform duration-150"
													class:rotate-90={open}
												></i>
											</button>
										{:else}
											<span class="w-6 shrink-0"></span>
										{/if}
										<i
											class="fa-solid {iconOf(node)} w-4 shrink-0 text-center {node.viewable
												? node.contentType === 'EN'
													? 'text-indigo-500'
													: node.contentType === 'GL' || hasChildren
														? 'text-primary-500'
														: 'text-surface-400-600'
												: 'text-surface-400-600'}"
											title={node.contentType === 'EN'
												? m.enclave()
												: node.contentType === 'PE'
													? safeTranslate('PERSONAL')
													: undefined}
											aria-hidden="true"
										></i>
										{#if node.viewable}
											<Anchor
												breadcrumbAction="push"
												href="/folders/{node.id}"
												label={node.name}
												class="truncate text-surface-900-100 hover:text-primary-600 hover:underline {hasChildren
													? 'font-semibold'
													: ''}"
												title={node.name}
												tabindex={-1}>{node.name}</Anchor
											>
										{:else}
											<span class="italic text-surface-500 truncate" title={m.domainTreeNoAccess()}
												>{node.name}</span
											>
										{/if}
										{#if hasChildren}
											<span
												class="text-xs text-surface-500 tabular-nums shrink-0"
												title={m.domainTreeFoldersBelow({ count: node.descendantCount })}
												>{node.children.length}</span
											>
										{/if}
									</div>
								</div>
							</td>
							<td role="gridcell" class="whitespace-nowrap">{folder?.ref_id ?? ''}</td>
							<td role="gridcell">
								<div class="max-w-[60ch] truncate" title={folder?.description || undefined}>
									{folder?.description ?? ''}
								</div>
							</td>
							<td role="gridcell">
								{#if labels.length}
									<div class="flex flex-wrap gap-1">
										{#each labels as label (label.id)}
											<span class="badge preset-tonal-secondary text-xs">{label.str}</span>
										{/each}
									</div>
								{/if}
							</td>
							<td role="gridcell" class="text-end whitespace-nowrap tabular-nums">
								{node.ownCount ?? ''}
								{#if below > 0}
									<span class="ms-1 text-xs text-surface-500"
										>{m.domainTreeObjectsBelow({ count: below })}</span
									>
								{/if}
							</td>
							<td role="gridcell" class="text-end">
								{#if node.viewable}
									<TableRowActions
										{model}
										URLModel="folders"
										deleteForm={folder ? deleteForm : null}
										detailURL="/folders/{node.id}"
										editURL={folder && !folder.builtin
											? `/folders/${node.id}/edit?next=${encodeURIComponent(page.url.pathname + page.url.search)}`
											: undefined}
										row={{ name: node.name, meta: folder ?? { id: node.id } }}
										preventDelete={!folder || Boolean(folder.builtin)}
										preventEdit={!folder || Boolean(folder.builtin)}
									/>
								{/if}
							</td>
						</tr>
					{/each}
				{/if}
			</tbody>
		</table>
	</div>

	<!-- A failed refresh keeps the previous rows on screen, so it must say so on its own. -->
	{#if loadFailed || (!loading && rows.length === 0)}
		<div class="py-8 text-center text-sm text-surface-500" data-testid="table-empty">
			{#if loadFailed}
				<p>{m.errorLoadingData()}</p>
				<button
					type="button"
					class="btn btn-sm preset-tonal-primary mt-2"
					onclick={() => void load()}
				>
					<i class="fa-solid fa-rotate-right"></i>
					{m.retry()}
				</button>
			{:else}
				<p>{m.noResultFound()}</p>
			{/if}
		</div>
	{/if}

	<footer
		class="flex justify-between items-center p-2 text-sm bg-surface-50-950 border-t border-surface-200-800"
	>
		<aside data-testid="domain-tree-count">
			{#if search}
				{m.domainTreeMatchCount({ count: matchCount, total: folderCount })}
			{:else if root}
				{m.domainTreeFolderCount({ count: folderCount })}
			{/if}
		</aside>
	</footer>
</div>
