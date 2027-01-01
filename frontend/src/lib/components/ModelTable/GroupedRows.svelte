<script lang="ts">
	import { untrack, type Snippet } from 'svelte';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { m } from '#paraglide/messages.js';
	import GroupedRows from './GroupedRows.svelte';
	import type { TableSource } from './types';

	interface Group {
		value: string | number;
		label: string | null;
		count: number;
		locked?: boolean;
	}

	interface Props {
		groupBy: string[];
		/** Filters, search and sort of the table, plus the groups this level sits in. */
		query: string;
		/** Bumped by the table to ask for a reload. */
		version: number;
		colspan: number;
		depth?: number;
		loadGroups: (field: string, query: string) => Promise<Group[] | null>;
		loadRows: (
			query: string,
			offset: number,
			limit: number
		) => Promise<{ rows: TableSource[]; total: number; failed: boolean }>;
		dataRow: Snippet<[TableSource]>;
		/** Rows of a closed group leave the screen, so they must leave the selection too. */
		onCollapse?: () => void;
	}

	let {
		groupBy,
		query,
		version,
		colspan,
		depth = 0,
		loadGroups,
		loadRows,
		dataRow,
		onCollapse
	}: Props = $props();

	const PAGE_SIZE = 10;
	const GROUP_PAGE_SIZE = 50;

	const field = $derived(groupBy[0]);
	const indent = $derived(`padding-inline-start: ${depth * 1.5 + 0.75}rem`);

	let groups: Group[] = $state.raw([]);
	let rows: TableSource[] = $state.raw([]);
	let total = $state(0);
	let shownGroups = $state(GROUP_PAGE_SIZE);
	let loading = $state(true);
	let loadingMore = $state(false);
	let reloading = $state(false);
	// Server offset of the next page: dropped duplicates still count as read.
	let offset = $state(0);
	let open: Record<string, boolean> = $state({});
	// Bumped by each reload, so answers to older requests are dropped.
	let request = 0;
	// Field and query of what is on screen: More must not mix them with a newer query.
	let shown = '';

	async function load(field: string | undefined, query: string, limit: number) {
		if (field) {
			const groups = await loadGroups(field, query);
			return { groups: groups ?? [], rows: [], total: 0, failed: groups === null };
		}
		return { groups: [], ...(await loadRows(query, 0, limit)) };
	}

	$effect(() => {
		void version;
		const token = ++request;
		reloading = true;
		// A reload keeps the rows already shown, in one request.
		const args = [field, query, untrack(() => Math.max(rows.length, PAGE_SIZE))] as const;
		untrack(() => load(...args)).then((result) => {
			if (token !== request) return;
			reloading = false;
			loading = false;
			const key = `${args[0]}|${args[1]}`;
			if (result.failed && key === shown) return;
			({ groups, rows, total } = result);
			offset = rows.length;
			shown = key;
		});
	});

	async function loadMore() {
		const token = request;
		loadingMore = true;
		const next = await loadRows(query, offset, PAGE_SIZE);
		loadingMore = false;
		if (token !== request || next.failed) return;
		offset += next.rows.length;
		// Rows shifted by an edit in between would come twice.
		const shown = new Set(rows.map((row) => row.meta.id));
		rows = [...rows, ...next.rows.filter((row) => !shown.has(row.meta.id))];
		total = next.total;
	}
</script>

{#snippet fullRow(content: Snippet)}
	<tr
		class="border-t border-surface-200-800 first:border-t-0 compact:block"
		oncontextmenu={(e) => e.stopPropagation()}
	>
		<td {colspan} class="p-0! compact:block">{@render content()}</td>
	</tr>
{/snippet}

{#if loading}
	{#snippet spinner()}
		<div class="py-2 text-surface-500" style={indent}>
			<i class="fa-solid fa-spinner fa-spin"></i>
		</div>
	{/snippet}
	{@render fullRow(spinner)}
{/if}

{#each groups.slice(0, shownGroups) as group (group.value)}
	{#snippet header()}
		<button
			type="button"
			class="flex w-full items-center gap-2 py-2 pr-3 text-left transition-colors hover:bg-surface-200-800 {depth
				? 'font-medium text-surface-700-300'
				: 'border-b border-surface-200-800 bg-surface-100-900 font-semibold'}"
			style={indent}
			aria-expanded={Boolean(open[group.value])}
			onclick={() => {
				if (open[group.value]) onCollapse?.();
				open[group.value] = !open[group.value];
			}}
			data-testid="table-group"
		>
			<i
				class="fa-solid fa-chevron-right w-3 text-xs text-surface-500 transition-transform {open[
					group.value
				]
					? 'rotate-90'
					: ''}"
			></i>
			<span class={group.value === '' ? 'text-surface-500' : ''}
				>{group.label === null ? m.hidden() : safeTranslate(group.label)}</span
			>
			{#if group.locked}
				<i class="fa-solid fa-lock text-yellow-600" title={m.isLocked()}></i>
			{/if}
			<span
				class="rounded-full bg-surface-200-800 px-2 py-0.5 text-xs font-medium text-surface-700-300 tabular-nums"
				>{group.count}</span
			>
		</button>
	{/snippet}
	{@render fullRow(header)}
	{#if open[group.value]}
		<GroupedRows
			groupBy={groupBy.slice(1)}
			query={`${query}&group_${field}=${encodeURIComponent(group.value)}`}
			{version}
			{colspan}
			depth={depth + 1}
			{loadGroups}
			{loadRows}
			{dataRow}
			{onCollapse}
		/>
	{/if}
{/each}

{#if groups.length > shownGroups}
	{#snippet moreGroups()}
		<button
			type="button"
			class="flex items-center gap-2 py-2 text-xs text-primary-700-300 hover:underline"
			style={indent}
			onclick={() => (shownGroups += GROUP_PAGE_SIZE)}
		>
			<i class="fa-solid fa-chevron-down w-3"></i>
			{m.more()} ({shownGroups}/{groups.length})
		</button>
	{/snippet}
	{@render fullRow(moreGroups)}
{/if}

{#each rows as row (row.meta.id)}
	{@render dataRow(row)}
{/each}

{#if rows.length < total && offset < total}
	{#snippet more()}
		<button
			type="button"
			class="flex items-center gap-2 py-2 text-xs text-primary-700-300 hover:underline disabled:opacity-50"
			style={indent}
			disabled={loadingMore || reloading}
			onclick={loadMore}
		>
			<i class="fa-solid {loadingMore ? 'fa-spinner fa-spin' : 'fa-chevron-down'} w-3"></i>
			{m.more()} ({rows.length}/{total})
		</button>
	{/snippet}
	{@render fullRow(more)}
{/if}
