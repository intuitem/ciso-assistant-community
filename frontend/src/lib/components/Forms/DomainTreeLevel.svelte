<script lang="ts">
	import { onMount } from 'svelte';
	import DomainTreeLevel from './DomainTreeLevel.svelte';
	import { m } from '#paraglide/messages.js';

	// One level of the domain tree, loaded when shown and a page at a time, so a
	// picker can browse any number of domains without loading them all. A domain
	// shown only because it leads to one the user may view is greyed and cannot
	// be picked.

	interface Node {
		uuid: string;
		name: string;
		viewable: boolean;
		has_children: boolean;
	}

	interface Props {
		/** The domain whose children are listed; left out, the top level. */
		parent?: string;
		selected?: string | null;
		onSelect: (domain: { id: string; name: string; path: { str: string }[] }) => void;
		depth?: number;
		ancestors?: string[];
	}

	let {
		parent = undefined,
		selected = null,
		onSelect,
		depth = 0,
		ancestors = []
	}: Props = $props();

	const PAGE = 50;
	let nodes = $state<Node[]>([]);
	let count = $state(0);
	let loading = $state(true);
	let failed = $state(false);
	let expanded = $state<Record<string, boolean>>({});

	async function load() {
		loading = true;
		failed = false;
		const params = new URLSearchParams({ limit: String(PAGE), offset: String(nodes.length) });
		if (parent) params.set('parent', parent);
		try {
			const res = await fetch(`/folders/tree-children?${params}`);
			if (!res.ok) throw new Error(String(res.status));
			const data = await res.json();
			nodes = [...nodes, ...data.results];
			count = data.count;
		} catch {
			failed = true;
		} finally {
			loading = false;
		}
	}

	onMount(load);
</script>

<ul class="list-none m-0 p-0" role={depth === 0 ? 'tree' : 'group'}>
	{#each nodes as node (node.uuid)}
		{@const isSelected = selected === node.uuid}
		<li class="list-none m-0 p-0" role="none">
			<div class="flex items-center" style="padding-left: {Math.min(depth, 6) * 14}px">
				{#if node.has_children}
					<button
						type="button"
						class="flex-shrink-0 w-5 h-6 flex items-center justify-center text-surface-500 hover:text-surface-600-400 transition-transform duration-150 {expanded[
							node.uuid
						]
							? 'rotate-90'
							: ''}"
						aria-label={m.iamGroupsToggleSubDomains({ domain: node.name })}
						aria-expanded={Boolean(expanded[node.uuid])}
						onclick={() => (expanded[node.uuid] = !expanded[node.uuid])}
					>
						<i class="fa-solid fa-chevron-right text-[9px]" aria-hidden="true"></i>
					</button>
				{:else}
					<span class="w-5 flex-shrink-0"></span>
				{/if}
				<button
					type="button"
					role="treeitem"
					aria-selected={isSelected}
					aria-label={node.name}
					class="flex-1 flex items-center gap-1.5 px-1.5 py-1 text-left rounded text-sm min-w-0 transition-colors {isSelected
						? 'bg-indigo-100 dark:bg-indigo-900 text-indigo-700 dark:text-indigo-300'
						: node.viewable
							? 'text-surface-700-300 hover:bg-indigo-50 dark:hover:bg-indigo-950 cursor-pointer'
							: 'text-surface-500 cursor-not-allowed'}"
					title={node.name}
					disabled={!node.viewable}
					onclick={() =>
						onSelect({
							id: node.uuid,
							name: node.name,
							path: ancestors.map((str) => ({ str }))
						})}
				>
					<i
						class="fa-solid fa-folder flex-shrink-0 text-xs {isSelected
							? 'text-indigo-500'
							: 'text-surface-500'}"
						aria-hidden="true"
					></i>
					<span class="truncate">{node.name}</span>
				</button>
			</div>
			{#if node.has_children && expanded[node.uuid]}
				<DomainTreeLevel
					parent={node.uuid}
					{selected}
					{onSelect}
					depth={depth + 1}
					ancestors={[...ancestors, node.name]}
				/>
			{/if}
		</li>
	{/each}
	{#if loading}
		<li class="px-2 py-1 text-sm text-surface-600-400" style="padding-left: {depth * 14 + 8}px">
			{m.loading()}
		</li>
	{:else if failed}
		<li class="px-2 py-1 text-sm text-error-500">
			{m.anErrorOccurred()}
			<button type="button" class="underline ml-1" onclick={load}>{m.retry()}</button>
		</li>
	{:else if nodes.length < count}
		<li style="padding-left: {Math.min(depth, 6) * 14 + 20}px">
			<button type="button" class="px-1.5 py-1 text-sm text-primary-700-300" onclick={load}>
				{m.showMore()} ({count - nodes.length})
			</button>
		</li>
	{:else if depth === 0 && nodes.length === 0}
		<li class="px-2 py-1 text-sm text-surface-600-400">{m.iamGroupsNoDomainMatch()}</li>
	{/if}
</ul>
