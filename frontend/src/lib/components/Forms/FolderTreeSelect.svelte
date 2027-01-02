<script lang="ts">
	import { getContext, onMount } from 'svelte';
	import { formFieldProxy, type SuperForm } from 'sveltekit-superforms';
	import * as m from '#paraglide/messages.js';
	import { page } from '$app/state';
	import type { CacheLock } from '#lib/utils/types.js';
	import FolderTreeNode, { type TreeNode } from '../FocusMode/FolderTreeNode.svelte';
	import { focusDefault, keepOnlyEnclaveOf } from './folder-tree';
	import { focusMode } from '#lib/utils/stores.js';

	const PERSONAL_SENTINEL = '__personal__';

	interface Props {
		form: SuperForm<any>;
		// The form field path
		field: string;
		label?: string;
		helpText?: string;
		nullable?: boolean;
		disabled?: boolean;
		hidden?: boolean;
		/** Force the required marker when the schema cannot express the condition. */
		required?: boolean;
		cacheLock?: CacheLock;
		cachedValue?: any;
		// Called whenever the selected value changes
		onChange?: (value: any) => void;
		// Called on mount with the initial value
		mount?: (value: any) => void;
		/**
		 * Exclude a specific node from the tree (used for parent_folder to avoid
		 * selecting the folder itself as its own parent).
		 * Accepts the object itself or a plain UUID string.
		 */
		optionsSelf?: any;
		/** Further folders to exclude with their subtree, as `optionsSelf` is. */
		excludedIds?: string[];
		/**
		 * Defaults to ['DO', 'GL']
		 * previous optionsEndpoint="folders?content_type=DO&content_type=GL".
		 * With 'GL', Global is the root of the tree; without it, Global is left
		 * out and the domains sit at the top level.
		 */
		contentTypes?: string[];
		/**
		 * Override the write-permission filter inherited from ModelForm context.
		 * Pass `null` to make every accessible folder selectable (e.g. when picking a
		 * folder as a setting reference, where write access on it isn't required).
		 */
		writePermission?: string | null;
		/**
		 * When set, only these folders are shown and can be picked. A folder kept
		 * only to reach an allowed one below it shows greyed out, as folders
		 * without write access do.
		 */
		allowedIds?: string[] | null;
		/**
		 * With 'EN' in contentTypes, list only the enclave holding the value the form
		 * opened with (an object already filed there), not every third-party workspace.
		 */
		onlyCurrentEnclave?: boolean;
	}

	let {
		form,
		field,
		label = undefined,
		helpText = undefined,
		nullable = false,
		disabled = false,
		hidden = false,
		required = false,
		cacheLock = {
			promise: new Promise((res) => res(null)),
			resolve: (x: any) => x
		},
		cachedValue = $bindable(),
		onChange = () => {},
		mount: mountCallback = () => null,
		optionsSelf = null,
		excludedIds = [],
		contentTypes = ['DO', 'GL'],
		writePermission = undefined,
		allowedIds = null,
		onlyCurrentEnclave = false
	}: Props = $props();

	// Write permission is inferred from ModelForm context: add_<model.name>.
	const defaultWritePermission = getContext<string | undefined>('folderTreeDefaultWritePermission');

	const { value, errors, constraints } = formFieldProxy(form, field);

	// "My space" (personal folder) is offered only for an object's own folder field,
	// and only once an admin has configured the personal-folders parent.
	const showMySpace = $derived(
		field === 'folder' &&
			!!page.data?.settings?.personal_folders &&
			!!page.data?.settings?.personal_folders_parent
	);

	let orgTree = $state<TreeNode | undefined>(undefined);
	let isOpen = $state(false);
	let searchQuery = $state('');
	let searchInputEl = $state<HTMLInputElement | null>(null);
	let triggerEl = $state<HTMLDivElement | null>(null);
	let sortAsc = $state(true);
	let selectedName = $state('');
	let selectedPath = $state<string[]>([]);
	// Which value the displayed name was resolved for, so a value set from outside
	// (e.g. a domain derived from the picked entity) refreshes the label.
	let resolvedFor = $state<string | null>(null);
	let isLoading = $state(false);

	let debouncedQuery = $state('');
	$effect(() => {
		const q = searchQuery;
		const t = setTimeout(() => {
			debouncedQuery = q;
		}, 150);
		return () => clearTimeout(t);
	});

	// Only the allowed folders, and the ones leading to them (greyed out: not
	// writable). A tree of thousands of folders narrows to the few on offer.
	function restrict(n: TreeNode, allowed: Set<string>): TreeNode | null {
		const children = (n.children ?? [])
			.map((c) => restrict(c, allowed))
			.filter((c): c is TreeNode => c !== null);
		const isAllowed = !!n.uuid && allowed.has(String(n.uuid));
		if (!isAllowed && !children.length) return null;
		return { ...n, writable: n.writable !== false && isAllowed, children };
	}
	const shownTree = $derived(
		orgTree && allowedIds ? restrict(orgTree, new Set(allowedIds.map(String))) : orgTree
	);

	//  optionsSelf / excludedIds exclusion
	const excludedSelf = $derived(
		optionsSelf
			? [
					String(
						typeof optionsSelf === 'object' ? (optionsSelf?.id ?? optionsSelf?.uuid) : optionsSelf
					)
				]
			: []
	);
	const excluded: ReadonlySet<string> = $derived(
		new Set([...excludedSelf, ...excludedIds.map(String)])
	);

	// Search walks the root on its own, then its children: results show the
	// path below Global, which every folder shares. The children are listed
	// beside the root, so excluding the root must drop them too.
	const topNodes = $derived(
		shownTree && !excluded.has(String(shownTree.uuid))
			? [{ ...shownTree, children: undefined }, ...(shownTree.children ?? [])]
			: []
	);
	const hasNodes = $derived(topNodes.length > 0);
	// A node of a type that is not accepted hides its whole subtree, so Global
	// can only be drawn as the root when it is accepted.
	const showRoot = $derived(!!shownTree && contentTypes.includes(shownTree.content_type));

	/** Recursively prune the excluded nodes (and their subtrees) from a node list. */
	function pruneExcluded(nodes: TreeNode[]): TreeNode[] {
		if (excluded.size === 0) return nodes;
		return nodes
			.filter((n) => !excluded.has(String(n.uuid)))
			.map((n) => ({
				...n,
				children: n.children ? pruneExcluded(n.children) : undefined
			}));
	}

	// What the tree draws: Global as the root with the domains under it, or the
	// domains alone when Global is not accepted. An excluded Global leaves
	// topNodes empty, so nothing is drawn.
	const rootNode = $derived(
		shownTree && showRoot && !excluded.has(String(shownTree.uuid))
			? { ...shownTree, children: pruneExcluded(shownTree.children ?? []) }
			: null
	);
	const sortedTopNodes = $derived.by(() => {
		const domains = shownTree?.children ?? [];
		const sorted = sortAsc
			? [...domains].sort((a, b) => a.name.localeCompare(b.name))
			: [...domains].sort((a, b) => b.name.localeCompare(a.name));
		return pruneExcluded(sorted);
	});

	//  Flat search results (DFS)
	type SearchResult = { node: TreeNode; path: string[] };

	const searchData = $derived.by(() => {
		const q = debouncedQuery.trim().toLowerCase();
		if (!q) return null;
		const results: SearchResult[] = [];
		function visit(n: TreeNode, ancestors: string[]) {
			// An excluded node's descendants are excluded too, as in the tree view.
			if (excluded.has(String(n.uuid))) return;
			const selectable =
				(!n.content_type || contentTypes.includes(n.content_type)) && n.writable !== false;
			if (selectable && n.uuid && n.name.toLowerCase().includes(q)) {
				results.push({ node: n, path: ancestors });
			}
			(n.children ?? []).forEach((c) => visit(c, [...ancestors, n.name]));
		}
		topNodes.forEach((n) => visit(n, []));
		results.sort((a, b) => a.node.name.localeCompare(b.node.name));
		return results;
	});

	$effect(() => {
		const v = $value;
		if (v && orgTree) {
			// Only traverse when the name isn't already known for this value
			// (edit mode / cache restore)
			if (selectedName && resolvedFor === String(v)) return;
			function findNode(n: TreeNode, anc: string[]): { name: string; path: string[] } | null {
				if (n.uuid === String(v)) return { name: n.name, path: anc };
				for (const c of n.children ?? []) {
					const found = findNode(c, [...anc, n.name]);
					if (found) return found;
				}
				return null;
			}
			const result = findNode(orgTree, []);
			if (result) {
				selectedName = result.name;
				selectedPath = result.path;
				resolvedFor = String(v);
			} else if (selectedName || resolvedFor) {
				// The value moved to a folder outside the tree (an enclave, say): showing
				// the previous name would misreport what the hidden input holds.
				selectedName = '';
				selectedPath = [];
				resolvedFor = null;
			}
		} else if (!v) {
			selectedName = '';
			selectedPath = [];
			resolvedFor = null;
		}
	});

	$effect(() => {
		cachedValue = $value;
	});

	//  Unique CSS class for click-outside detection
	const selectorClass = `folder-tree-select-${field.replace(/_/g, '-')}`;

	function handleSelect(id: string, name: string, path: string[] = []) {
		$value = id;
		selectedName = name;
		selectedPath = path;
		resolvedFor = String(id);
		isOpen = false;
		searchQuery = '';
		onChange($value);
	}

	// In focus mode an object's own domain starts on the focused one. Only a required
	// field that is still empty: an optional picker left empty means something (a
	// portal tile then lets the clicker choose), and a value the form already holds
	// (edit, preset, cache) stands.
	function applyFocusDefault() {
		if (field !== 'folder' || nullable || disabled || $value || !shownTree) return;
		const choice = focusDefault(shownTree, $focusMode.id, contentTypes, excluded);
		if (choice) handleSelect(choice.id, choice.name, choice.path);
	}

	function handleClear(e: MouseEvent) {
		e.stopPropagation();
		$value = null;
		selectedName = '';
		selectedPath = [];
		resolvedFor = null;
		isOpen = false;
		onChange(null);
	}

	function toggleDropdown() {
		if (disabled) return;
		if (isOpen) searchQuery = '';
		// Placed before it renders, so it never shows at the viewport's corner.
		else place();
		isOpen = !isOpen;
	}

	// Escape closes the dropdown, and only the dropdown: a modal holding the
	// select must not close with it and lose what was typed.
	function handleKeydown(event: KeyboardEvent) {
		if (event.key !== 'Escape' || !isOpen) return;
		event.preventDefault();
		event.stopPropagation();
		isOpen = false;
		searchQuery = '';
	}

	function handleClickOutside(event: MouseEvent) {
		const target = event.target as HTMLElement;
		if (!target.closest('.' + selectorClass)) {
			isOpen = false;
			searchQuery = '';
		}
	}

	$effect(() => {
		if (isOpen) {
			document.addEventListener('click', handleClickOutside);
			// Focus search input on next tick so the element is in the DOM
			queueMicrotask(() => searchInputEl?.focus({ preventScroll: true }));
			return () => document.removeEventListener('click', handleClickOutside);
		}
	});

	//  Dropdown placement: fixed and positioned against the trigger, so no
	//  scrolling container (a modal, a card) can clip it, while it stays in the
	//  select's DOM (click-outside detection, locators scoped to the field). It
	//  opens upwards when the room below is short and the room above is larger.
	const DROPDOWN_MAX_HEIGHT = 352; // 22rem
	const DROPDOWN_MIN_WIDTH = 256;
	const GAP = 4;
	const MARGIN = 8;
	let dropdownStyle = $state('');

	function place() {
		const rect = triggerEl?.getBoundingClientRect();
		if (!rect) return;
		const below = window.innerHeight - rect.bottom - GAP - MARGIN;
		const above = rect.top - GAP - MARGIN;
		const upwards = below < DROPDOWN_MAX_HEIGHT && above > below;
		const maxHeight = Math.min(DROPDOWN_MAX_HEIGHT, Math.max(upwards ? above : below, 120));
		const width = Math.max(rect.width, DROPDOWN_MIN_WIDTH);
		const left = Math.max(MARGIN, Math.min(rect.left, window.innerWidth - width - MARGIN));
		const vertical = upwards
			? `bottom: ${window.innerHeight - rect.top + GAP}px`
			: `top: ${rect.bottom + GAP}px`;
		dropdownStyle = `left: ${left}px; width: ${width}px; max-height: ${maxHeight}px; ${vertical}`;
	}

	$effect(() => {
		if (!isOpen) return;
		place();
		// Capture: a scroll inside any container (the modal) moves the trigger.
		window.addEventListener('scroll', place, true);
		window.addEventListener('resize', place);
		return () => {
			window.removeEventListener('scroll', place, true);
			window.removeEventListener('resize', place);
		};
	});

	//  Mount: fetch org_tree immediately; also handle cache lock independently
	onMount(() => {
		if (hidden) return;

		// Fetch org_tree right away

		isLoading = true;
		const includeEnclaves = contentTypes.includes('EN');
		const effectivePerm = writePermission !== undefined ? writePermission : defaultWritePermission;
		const writePerm = effectivePerm ? `&write_perm=${encodeURIComponent(effectivePerm)}` : '';
		fetch(
			`/folders/org_tree/?include_perimeters=false${includeEnclaves ? '&include_enclaves=true' : ''}${writePerm}`
		)
			.then((res) => {
				if (res.ok) return res.json();
			})
			.then((data) => {
				if (!data) return;
				orgTree = onlyCurrentEnclave ? (keepOnlyEnclaveOf(data, $value) ?? undefined) : data;
				applyFocusDefault();
			})
			.catch((e) => console.error('FolderTreeSelect: failed to fetch org_tree', e))
			.finally(() => (isLoading = false));

		// Cache lock resolves when a cached value is available (create + caching=true).
		// In edit mode this promise may never resolve, so keep it independent.
		cacheLock.promise.then((cacheResult) => {
			if (cacheResult !== null && cacheResult !== undefined) {
				$value = cacheResult;
			}
			// Fire mount callback once we know the initial value
			if ($value) mountCallback($value);
		});
	});
</script>

<!-- Hidden input — renders only the hidden field, skipping all UI -->
{#if hidden}
	<input type="hidden" name={field} value={$value ?? ''} />
{:else}
	<!-- svelte-ignore a11y_no_static_element_interactions -->
	<div
		data-testid="form-input-{field.replace(/_/g, '-')}"
		class="{selectorClass} relative"
		onkeydown={handleKeydown}
	>
		<!-- Needed for multipart/form-data forms (e.g. with file attachments) -->
		<input type="hidden" name={field} value={$value ?? ''} />
		{#if label !== undefined}
			<label class="block text-sm font-semibold mb-1" for="folder-tree-select-btn-{field}">
				{label}
				{#if required || $constraints?.required}
					<span class="text-red-500">*</span>
				{/if}
			</label>
		{/if}

		{#if $errors && $errors.length > 0}
			<div class="mb-1">
				{#each $errors as error}
					<p class="text-error-500 text-xs font-medium">{error}</p>
				{/each}
			</div>
		{/if}

		<!-- Trigger button -->
		<div class="relative" bind:this={triggerEl}>
			<button
				id="folder-tree-select-btn-{field}"
				type="button"
				onclick={toggleDropdown}
				{disabled}
				class="input bg-surface-100-900 flex items-center gap-2 w-full text-left px-3 py-2 text-sm
					{disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'}
					{$errors && $errors.length > 0 ? 'border-red-400' : ''}"
			>
				<i class="fa-solid fa-folder text-surface-500 flex-shrink-0 text-xs"></i>
				<span class="flex-1 min-w-0 truncate">
					{#if selectedName}
						{#if selectedPath.length > 0}
							<span class="text-surface-400-600 text-xs">{selectedPath.join(' / ')} / </span>
						{/if}
						<span class="text-surface-900-300">{selectedName}</span>
					{:else}
						<span class="text-surface-600-400">{m.selectDomain()}</span>
					{/if}
				</span>
				{#if isLoading}
					<i class="fa-solid fa-spinner animate-spin text-surface-500 text-xs flex-shrink-0"></i>
				{:else if selectedName && nullable}
					<!-- clear button rendered separately below -->
				{:else}
					<i
						class="fa-solid fa-chevron-down text-surface-500 text-xs flex-shrink-0 transition-transform {isOpen
							? 'rotate-180'
							: ''}"
					></i>
				{/if}
			</button>

			<!-- Clear button -->
			{#if selectedName && nullable && !disabled}
				<button
					type="button"
					onclick={handleClear}
					class="absolute right-2 top-1/2 -translate-y-1/2 p-1 rounded hover:bg-surface-200-800 transition-colors z-10 text-surface-500 hover:text-surface-600-400"
					title={m.clearSelection()}
				>
					<i class="fa-solid fa-xmark text-xs"></i>
				</button>
			{/if}
		</div>

		{#if helpText}
			<p class="text-xs text-surface-500 mt-0.5">{helpText}</p>
		{/if}

		<!-- Dropdown -->
		{#if isOpen}
			<!-- Fixed, above modals (z-999): see place(). -->
			<div
				class="fixed bg-surface-50-950 rounded-lg shadow-lg border border-surface-200-800 z-[1000] flex flex-col"
				style={dropdownStyle}
			>
				<!-- Header: sort toggle + search input -->
				<div class="p-2 border-b border-surface-100-900 space-y-2 flex-shrink-0">
					<div class="flex items-center justify-between gap-1">
						<div class="relative w-full">
							<i
								class="fa-solid fa-magnifying-glass absolute left-2 top-1/2 -translate-y-1/2 text-surface-500 text-xs pointer-events-none"
							></i>
							<input
								type="text"
								class="input w-full pl-6 pr-2 py-1 text-sm border border-surface-200-800 rounded focus:outline-hidden focus:ring-1 focus:ring-indigo-300"
								placeholder={m.searchPlaceholder()}
								bind:value={searchQuery}
								bind:this={searchInputEl}
								onclick={(e) => e.stopPropagation()}
							/>
						</div>
						{#if !searchData}
							<button
								type="button"
								onclick={(e) => {
									e.stopPropagation();
									sortAsc = !sortAsc;
								}}
								class="flex items-center gap-1 text-xs text-surface-600-400 hover:text-indigo-600 transition-colors"
								title={sortAsc ? m.sortDescending() : m.sortAscending()}
							>
								<i class={sortAsc ? 'fa-solid fa-arrow-down-a-z' : 'fa-solid fa-arrow-down-z-a'}
								></i>
								<span>{sortAsc ? 'A→Z' : 'Z→A'}</span>
							</button>
						{/if}
					</div>
				</div>

				<!-- List -->
				<ul class="list-none p-0 m-0 overflow-y-auto flex-1 py-1 px-1">
					{#if !hasNodes && !isLoading}
						<li class="px-3 py-2 text-sm text-surface-500 text-center list-none">
							{m.noDomainsAvailable()}
						</li>
					{:else if searchData}
						<!-- Flat results with breadcrumb -->
						{#each searchData as result (result.node.uuid)}
							<li class="list-none">
								<button
									type="button"
									role="option"
									aria-selected={$value === String(result.node.uuid)}
									class="w-full px-2 py-1.5 text-left hover:bg-indigo-50 dark:hover:bg-indigo-950 rounded transition-colors
										{$value === String(result.node.uuid) ? 'bg-indigo-100 dark:bg-indigo-900' : ''}"
									onclick={(e) => {
										e.stopPropagation();
										handleSelect(String(result.node.uuid), result.node.name, result.path);
									}}
									title={[...result.path, result.node.name].join(' / ')}
								>
									{#if result.path.length > 0}
										<div class="text-[10px] text-surface-500 truncate leading-tight mb-0.5">
											{result.path.length > 2
												? '… / ' + result.path.slice(-2).join(' / ')
												: result.path.join(' / ')}
										</div>
									{/if}
									<div class="flex items-center gap-1.5">
										<i
											class="fa-solid fa-folder flex-shrink-0 text-xs {$value ===
											String(result.node.uuid)
												? 'text-indigo-500'
												: 'text-surface-500'}"
										></i>
										<span
											class="truncate text-sm font-semibold text-indigo-700 dark:text-indigo-300"
										>
											{result.node.name}
										</span>
										{#if $value === String(result.node.uuid)}
											<i class="fa-solid fa-check ml-auto flex-shrink-0 text-indigo-500 text-xs"
											></i>
										{/if}
									</div>
								</button>
							</li>
						{/each}
						{#if searchData.length === 0}
							<li class="px-3 py-2 text-sm text-surface-500 text-center list-none">
								{m.noResultFound()}
							</li>
						{/if}
					{:else}
						{#if showMySpace}
							<li class="list-none">
								<button
									type="button"
									role="option"
									aria-selected={$value === PERSONAL_SENTINEL}
									class="w-full px-2 py-1.5 text-left hover:bg-indigo-50 dark:hover:bg-indigo-950 rounded transition-colors
										{$value === PERSONAL_SENTINEL ? 'bg-indigo-100 dark:bg-indigo-900' : ''}"
									onclick={(e) => {
										e.stopPropagation();
										handleSelect(PERSONAL_SENTINEL, m.mySpace(), []);
									}}
								>
									<div class="flex items-center gap-1.5">
										<i class="fa-solid fa-user flex-shrink-0 text-xs text-violet-500"></i>
										<span class="truncate text-sm font-semibold">{m.mySpace()}</span>
										{#if $value === PERSONAL_SENTINEL}
											<i class="fa-solid fa-check ml-auto flex-shrink-0 text-violet-500 text-xs"
											></i>
										{/if}
									</div>
								</button>
							</li>
						{/if}
						{#if rootNode}
							<!-- The displayed path starts below Global, as it does in search results -->
							<FolderTreeNode
								node={rootNode}
								{sortAsc}
								{contentTypes}
								focusId={$value ? String($value) : null}
								onSelect={(id, name, path) => handleSelect(id, name, path.slice(1))}
								depth={0}
								expanded={true}
							/>
						{:else}
							{#each sortedTopNodes as node (node.uuid ?? node.name)}
								<FolderTreeNode
									{node}
									{sortAsc}
									{contentTypes}
									focusId={$value ? String($value) : null}
									onSelect={handleSelect}
									depth={0}
								/>
							{/each}
						{/if}
					{/if}
				</ul>
			</div>
		{/if}
	</div>
{/if}
