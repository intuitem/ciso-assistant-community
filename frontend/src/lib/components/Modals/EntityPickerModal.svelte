<script lang="ts">
	import { SvelteMap } from 'svelte/reactivity';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { m } from '#paraglide/messages.js';
	import { getModalStore, type ModalStore } from './stores';
	import SegmentedControl from '#lib/components/Forms/SegmentedControl.svelte';
	import type { EntityPickerOptions } from '#lib/utils/entityPicker.js';

	// Canonical picker types live in entityPicker.ts; the modal just adds the
	// Skeleton-injected `parent`.
	type Props = EntityPickerOptions & { parent: any };

	let {
		parent,
		endpoint,
		title,
		subtitle,
		labelField = 'str',
		secondaryField,
		scopeFilters = {},
		activeField,
		confirmLabel,
		kinds,
		onConfirm
	}: Props = $props();

	// With several kinds, the one being listed: the first until the switch is used.
	let kindKey = $state<string | undefined>(undefined);
	const kind = $derived(kinds?.find((k) => k.key === kindKey) ?? kinds?.[0]);
	// What is listed: the picker's own source, or the current kind over it.
	const source = $derived({
		endpoint,
		labelField,
		secondaryField,
		scopeFilters,
		activeField,
		icon: undefined,
		...kind
	});

	const modalStore: ModalStore = getModalStore();
	const PAGE_SIZE_OPTIONS = [10, 25, 50, 100];

	const selected = new SvelteMap<string, any>();
	let rows = $state<any[]>([]);
	let count = $state(0);
	let offset = $state(0);
	let pageSize = $state(10);
	let query = $state('');
	let includeInactive = $state(false);
	let loading = $state(false);
	let loadError = $state(false);
	let saving = $state(false);
	let saveError = $state(false);
	let debounce: ReturnType<typeof setTimeout> | null = null;
	// Monotonic request id: a slow earlier response must not overwrite a newer one.
	let loadSeq = 0;

	function buildParams(extra: Record<string, string> = {}) {
		const p = new URLSearchParams();
		for (const [k, v] of Object.entries(source.scopeFilters ?? {}))
			if (v != null && v !== '') p.set(k, v);
		if (source.activeField && !includeInactive) p.set(source.activeField, 'true');
		if (query.trim()) p.set('search', query.trim());
		for (const [k, v] of Object.entries(extra)) p.set(k, v);
		return p;
	}

	async function load() {
		const seq = ++loadSeq;
		loading = true;
		loadError = false;
		// Selection is scoped to the visible page: any view change (page, search,
		// page size, filters) clears it, so what you confirm is what you see.
		selected.clear();
		try {
			const p = buildParams({ limit: String(pageSize), offset: String(offset) });
			const res = await fetch(`/${source.endpoint}/autocomplete?${p.toString()}`);
			if (seq !== loadSeq) return; // superseded by a newer request
			if (res.ok) {
				const data = await res.json();
				if (seq !== loadSeq) return;
				rows = data?.results ?? data ?? [];
				count = data?.count ?? rows.length;
			} else {
				loadError = true;
			}
		} catch {
			if (seq === loadSeq) loadError = true;
		} finally {
			if (seq === loadSeq) loading = false;
		}
	}

	function reloadFromStart() {
		offset = 0;
		load();
	}

	function onSearch(value: string) {
		query = value;
		if (debounce) clearTimeout(debounce);
		debounce = setTimeout(reloadFromStart, 200);
	}

	function toggleInactive() {
		includeInactive = !includeInactive;
		reloadFromStart();
	}

	function selectKind(key: string) {
		if (key === kind?.key) return;
		kindKey = key;
		// Rows of the other kind must not stay selectable while the new list loads.
		rows = [];
		count = 0;
		reloadFromStart();
	}

	function toggle(row: any) {
		if (selected.has(row.id)) selected.delete(row.id);
		else selected.set(row.id, row);
	}

	// Select/deselect all rows on the current page.
	const pageAllSelected = $derived(rows.length > 0 && rows.every((r) => selected.has(r.id)));

	function toggleSelectAllPage() {
		if (pageAllSelected) rows.forEach((r) => selected.delete(r.id));
		else rows.forEach((r) => selected.set(r.id, r));
	}

	function fieldValue(o: any, path?: string) {
		if (!o || !path) return undefined;
		return path.split('.').reduce((acc, k) => acc?.[k], o);
	}

	function label(o: any): string {
		return fieldValue(o, source.labelField) ?? o?.str ?? o?.email ?? o?.id ?? '';
	}

	function initials(o: any): string {
		// Prefer the display string (name) so avatars stay meaningful even when the
		// primary label is the email.
		const parts = String(o?.str ?? label(o))
			.trim()
			.split(/\s+/)
			.filter(Boolean);
		if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
		return (parts[0]?.slice(0, 2) ?? '?').toUpperCase();
	}

	const pageEnd = $derived(Math.min(offset + pageSize, count));
	const hasPrev = $derived(offset > 0);
	const hasNext = $derived(offset + pageSize < count);

	function prev() {
		if (!hasPrev) return;
		offset = Math.max(0, offset - pageSize);
		load();
	}
	function next() {
		if (!hasNext) return;
		offset = offset + pageSize;
		load();
	}

	function setPageSize(n: number) {
		pageSize = n;
		offset = 0;
		load();
	}

	async function confirm() {
		saving = true;
		saveError = false;
		try {
			await onConfirm([...selected.keys()], kind?.key);
			// Stay open and reload so the confirmed items drop out of the list
			// (add-only scope filters) and the user can pick the next page —
			// large selections are composed page by page, confirm by confirm.
			reloadFromStart();
		} catch (e) {
			// Keep the modal open so the selection isn't lost and the failure is visible.
			saveError = true;
			console.error('Entity picker confirm failed:', e);
		} finally {
			saving = false;
		}
	}

	load();
</script>

{#if $modalStore[0]}
	<div
		class="card bg-surface-50-950 shadow-xl w-[860px] max-w-[94vw] p-0 rounded-lg overflow-hidden"
	>
		<header class="flex items-center justify-between px-5 py-4 border-b border-surface-200-800">
			<div>
				<h3 class="text-lg font-medium">{title ?? safeTranslate('selectExisting')}</h3>
				{#if subtitle}
					<p class="text-sm text-surface-600-400">{subtitle}</p>
				{/if}
			</div>
			<button type="button" aria-label={m.close()} class="p-1" onclick={parent.onClose}>
				<i class="fa-solid fa-xmark"></i>
			</button>
		</header>

		<div class="flex items-center gap-2 px-5 pt-4 pb-2">
			{#if kinds && kinds.length > 1}
				<SegmentedControl
					options={kinds.map((k) => ({ value: k.key, label: k.label }))}
					value={kind?.key}
					onChange={selectKind}
					size="sm"
					ariaLabel={safeTranslate('type')}
				/>
			{/if}
			<div class="relative flex-1">
				<i
					class="fa-solid fa-magnifying-glass absolute left-3 top-1/2 -translate-y-1/2 text-surface-400"
				></i>
				<input
					type="text"
					class="input pl-9"
					placeholder={safeTranslate('search')}
					oninput={(e) => onSearch(e.currentTarget.value)}
				/>
			</div>
			{#if source.activeField}
				<label class="flex items-center gap-2 text-sm text-surface-600-400 whitespace-nowrap">
					<input
						type="checkbox"
						class="checkbox"
						checked={includeInactive}
						onchange={toggleInactive}
					/>
					{safeTranslate('includeInactive')}
				</label>
			{/if}
		</div>

		<div class="flex items-center px-5 pb-1 min-h-[28px]">
			{#if rows.length > 0 && !loading}
				<label class="flex items-center gap-2 text-sm text-surface-600-400 cursor-pointer">
					<input
						type="checkbox"
						class="checkbox"
						checked={pageAllSelected}
						onchange={toggleSelectAllPage}
					/>
					{safeTranslate('selectAll')}
				</label>
			{/if}
		</div>

		<div class="h-[520px] max-h-[62vh] overflow-y-auto px-3">
			{#if loading}
				<div class="flex items-center justify-center h-full text-surface-500">
					<i class="fa-solid fa-circle-notch fa-spin"></i>
				</div>
			{:else if loadError}
				<div class="flex items-center justify-center h-full text-error-500 text-sm">
					<i class="fa-solid fa-triangle-exclamation mr-2"></i>{safeTranslate('error')}
				</div>
			{:else if rows.length === 0}
				<div class="flex items-center justify-center h-full text-surface-500 text-sm">
					{safeTranslate('noResults')}
				</div>
			{:else}
				{#each rows as row}
					{@const secondary = fieldValue(row, source.secondaryField)}
					<button
						type="button"
						class="w-full flex items-center gap-3 px-2 py-2 rounded text-left hover:bg-surface-100-900 {selected.has(
							row.id
						)
							? 'bg-primary-50-950'
							: ''}"
						onclick={() => toggle(row)}
					>
						<i
							class="fa-{selected.has(row.id) ? 'solid' : 'regular'} fa-square{selected.has(row.id)
								? '-check'
								: ''} text-lg {selected.has(row.id) ? 'text-primary-500' : 'text-surface-400'}"
						></i>
						<span
							class="w-8 h-8 rounded-full bg-primary-100-900 text-primary-700-300 flex items-center justify-center text-xs font-medium shrink-0"
						>
							{#if source.icon}<i class={source.icon}></i>{:else}{initials(row)}{/if}
						</span>
						<span class="flex-1 min-w-0 flex items-baseline gap-2">
							<span class="truncate max-w-[45%]">{label(row)}</span>
							{#if secondary && secondary !== label(row)}
								<span class="truncate text-surface-600-400">({secondary})</span>
							{/if}
							{#if source.activeField && row[source.activeField] === false}
								<span
									class="shrink-0 text-xs px-2 rounded-full bg-surface-200-800 text-surface-600-400"
									>{safeTranslate('inactive')}</span
								>
							{/if}
						</span>
					</button>
				{/each}
			{/if}
		</div>

		<div
			class="flex items-center justify-between px-5 py-2 border-y border-surface-200-800 text-sm text-surface-600-400"
		>
			<span class="flex items-center gap-3">
				<span>
					{count === 0 ? '0' : `${offset + 1}–${pageEnd}`}
					{safeTranslate('of')}
					{count.toLocaleString()}
				</span>
				<label class="flex items-center gap-2">
					{safeTranslate('show')}
					<select
						class="select select-sm h-8 w-auto py-0"
						value={pageSize}
						onchange={(e) => setPageSize(Number(e.currentTarget.value))}
					>
						{#each PAGE_SIZE_OPTIONS as opt}
							<option value={opt}>{opt}</option>
						{/each}
					</select>
					{safeTranslate('entries')}
				</label>
			</span>
			<span class="flex items-center gap-1">
				<button
					type="button"
					aria-label={safeTranslate('previous')}
					class="btn-icon btn-icon-sm"
					disabled={!hasPrev}
					onclick={prev}
				>
					<i class="fa-solid fa-chevron-left"></i>
				</button>
				<button
					type="button"
					aria-label={safeTranslate('next')}
					class="btn-icon btn-icon-sm"
					disabled={!hasNext}
					onclick={next}
				>
					<i class="fa-solid fa-chevron-right"></i>
				</button>
			</span>
		</div>

		<footer class="flex items-center justify-end gap-3 px-5 py-3 border-t border-surface-200-800">
			{#if saveError}
				<span class="mr-auto text-sm text-error-500">
					<i class="fa-solid fa-triangle-exclamation mr-1"></i>{safeTranslate('error')}
				</span>
			{/if}
			<button type="button" class="btn preset-tonal" onclick={parent.onClose}>{m.close()}</button>
			<button
				type="button"
				class="btn preset-filled-primary-500"
				disabled={saving || loading || selected.size === 0}
				onclick={confirm}
			>
				{confirmLabel ?? m.save()}{selected.size > 0 ? ` (${selected.size})` : ''}
			</button>
		</footer>
	</div>
{/if}
