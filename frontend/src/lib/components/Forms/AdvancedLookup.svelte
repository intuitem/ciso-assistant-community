<script lang="ts" module>
	/** What a select field stores for one object. */
	export interface LookupOption {
		value: string | number;
		label: string;
		translatedLabel?: string;
		[key: string]: unknown;
	}
</script>

<script lang="ts">
	/**
	 * POC. Large dialog to compose the value of a select field over a model's
	 * objects: the model's list-view filters in a side rail, its list-view columns
	 * in a paged table. A multi-select ticks any number of rows, a single-select
	 * picks one. The field stays the owner of the value: this edits a draft of
	 * it, handed back on "Apply".
	 */
	import { setContext } from 'svelte';
	import { get } from 'svelte/store';
	import { SvelteMap, SvelteSet } from 'svelte/reactivity';
	import { page } from '$app/state';
	import { defaults, superForm } from 'sveltekit-superforms';
	import { zod4 as zod } from 'sveltekit-superforms/adapters';
	import { z } from 'zod';
	import SuperForm from '#lib/components/Forms/Form.svelte';
	import SegmentedControl from '#lib/components/Forms/SegmentedControl.svelte';
	import { listViewFields, type ListViewFilterConfig } from '#lib/utils/table.js';
	import { isFieldFlagEnabled, URL_MODEL_MAP } from '#lib/utils/crud.js';
	import { DATE_FIELDS_TO_FORMAT, ISO_8601_REGEX } from '#lib/utils/constants.js';
	import { formatDateOrDateTime } from '#lib/utils/datetime.js';
	import { isMaskedPlaceholder } from '#lib/utils/related-visibility.js';
	import { normalizeSearchString } from '#lib/utils/helpers.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import ColumnResizer from '#lib/components/utils/ColumnResizer.svelte';
	import {
		columnStyleWidth,
		parseColumnWidthState,
		tableWidth,
		type ColumnWidthState
	} from '#lib/utils/column-resize.js';
	import { tableColumnWidths } from '#lib/utils/stores.js';
	import { isBelowMd } from '#lib/utils/viewport.js';
	import { getLocale } from '#paraglide/runtime.js';
	import { m } from '#paraglide/messages.js';

	interface Props {
		/** Dialog title: the label of the field being filled. */
		title: string;
		/** List endpoint with the field's own scope query, e.g. "/assets?type=PR". */
		endpoint: string;
		/** The field's current selection, which seeds the draft. */
		selected: LookupOption[];
		/** Whether the field holds several objects, or one. */
		multiple: boolean;
		/** Whether the field may be left empty. */
		clearable: boolean;
		/** Turns a list row into the option the field stores; undefined for a row that cannot be picked. */
		toOption: (row: Record<string, any>) => LookupOption | undefined;
		onApply: (options: LookupOption[]) => void;
		onClose: () => void;
	}

	let { title, endpoint, selected, multiple, clearable, toOption, onApply, onClose }: Props =
		$props();

	// The filter widgets are form fields too: without this they would report to
	// the form this lookup was opened from, under their own field names.
	setContext('updateMissingConstraint', undefined);
	setContext('formKeepsHiddenLinks', false);

	const [path, scopeQuery = ''] = endpoint.replace(/^\//, '').split('?');
	const urlModel = path.replace(/\/autocomplete$/, '').replace(/\/$/, '');
	// A lightweight /autocomplete payload only carries the display string.
	const config = path.endsWith('/autocomplete')
		? undefined
		: (listViewFields as Record<string, any>)[urlModel];
	const scopeParams = new URLSearchParams(scopeQuery);
	const flaggedFields: Record<string, any> = URL_MODEL_MAP[urlModel]?.flaggedFields ?? {};
	const featureFlags = page.data?.featureflags ?? {};

	// The filters of the model's list page, minus those the field's scope already fixes.
	const filters: Record<string, ListViewFilterConfig> = Object.fromEntries(
		Object.entries(
			(config?.filters ?? {}) as Record<string, ListViewFilterConfig | undefined>
		).filter((entry): entry is [string, ListViewFilterConfig] => {
			const [key, filter] = entry;
			if (!filter?.component || filter.hide) return false;
			if ((filter.params ?? [key]).some((param) => scopeParams.has(param))) return false;
			return isFieldFlagEnabled(flaggedFields[key], featureFlags);
		})
	);
	const filterFields = Object.keys(filters);

	const LABEL_COLUMN = '__label';
	const MAX_COLUMNS = 7;
	// Shown raw: free text, never a choice value to translate.
	const RAW_TEXT_COLUMNS = ['name', 'description', 'observation', 'ref_id', 'key', 'str', 'email'];

	// The columns of the model's list page; the field's own label when it has none.
	const allColumns: { key: string; head: string }[] = (() => {
		const body: string[] = config?.body ?? [];
		const head: string[] = config?.head ?? [];
		const all = body
			.map((key, index) => ({ key, head: head[index] ?? key }))
			.filter(({ key }) => isFieldFlagEnabled(flaggedFields[key], featureFlags));
		return all.length > 0 ? all : [{ key: LABEL_COLUMN, head: 'name' }];
	})();
	// Columns holding values this plain-text table cannot show (structured
	// objects the list page draws with its own components). Only ever grows,
	// so the layout does not jump back and forth between pages.
	const unrenderable = new SvelteSet<string>();
	const columns = $derived.by(() => {
		const shown = allColumns.filter((column) => !unrenderable.has(column.key));
		const kept = shown.slice(0, MAX_COLUMNS);
		// The domain tells apart two objects of the same name: never cut it.
		const folder = shown.find((column) => column.key === 'folder');
		if (folder && !kept.includes(folder)) kept[kept.length - 1] = folder;
		return kept;
	});

	// Columns the API cannot order by, as on the list page: the computed ones the
	// model declares, and multi-value ones (an array, even when empty). The API
	// drops such an ordering in silence, so their header is not a sort button.
	const unsortable = new SvelteSet<string>([
		LABEL_COLUMN,
		...(URL_MODEL_MAP[urlModel]?.unsortableColumns ?? [])
	]);

	// The rest share what is left.
	const COLUMN_WIDTHS: Record<string, string> = {
		ref_id: 'w-36',
		name: 'w-[30%]',
		str: 'w-[30%]',
		[LABEL_COLUMN]: 'w-full'
	};

	const SELECT_COLUMN = '__select';
	const widthKey = `lookup|${urlModel}`;

	// Column widths set by hand, as on list pages. `dragWidths` follows a drag
	// in progress; the widths are saved once it ends.
	let dragWidths: ColumnWidthState | undefined | null = $state(null);
	const columnWidths = $derived(
		dragWidths !== null ? dragWidths : parseColumnWidthState($tableColumnWidths[widthKey])
	);
	function onColumnWidths(next: ColumnWidthState | undefined, done: boolean) {
		if (!done) {
			dragWidths = next;
			return;
		}
		const saved = { ...$tableColumnWidths };
		if (next) saved[widthKey] = next;
		else delete saved[widthKey];
		$tableColumnWidths = saved;
		dragWidths = null;
	}
	const widthColumns = $derived([SELECT_COLUMN, ...columns.map((column) => column.key)]);

	const PAGE_SIZE_OPTIONS = [25, 50, 100];

	const draft = new SvelteMap<string, LookupOption>(selected.map((o) => [String(o.value), o]));
	let view = $state<'all' | 'selection'>('all');
	let showFilters = $state(filterFields.length > 0 && !get(isBelowMd));
	let rows = $state<Record<string, any>[]>([]);
	let count = $state(0);
	let offset = $state(0);
	let pageSize = $state(PAGE_SIZE_OPTIONS[0]);
	let query = $state('');
	// The selection is searched on its own, in place: each view keeps its search.
	let selectionQuery = $state('');
	let sort = $state<{ key: string; descending: boolean } | null>(null);
	let loading = $state(false);
	let loadError = $state(false);
	let debounce: ReturnType<typeof setTimeout> | null = null;
	// Monotonic request id: a slow earlier response must not overwrite a newer one.
	let loadSeq = 0;

	type FilterEntry = { value: string; param?: string };
	let filterValues = $state<Record<string, FilterEntry[]>>({});
	// Bumped on reset so filters holding their own state (date ranges) remount cleared.
	let filterResetKey = $state(0);
	const filterCount = $derived(
		Object.values(filterValues).reduce((total, values) => total + values.length, 0)
	);

	const filterSchema = z.object(
		Object.fromEntries(filterFields.map((key) => [key, z.array(z.string()).optional().nullable()]))
	);
	const filterForm = superForm(defaults({}, zod(filterSchema)), {
		SPA: true,
		validators: zod(filterSchema),
		dataType: 'json',
		invalidateAll: false,
		applyAction: false,
		resetForm: false,
		taintedMessage: false
	});

	async function load() {
		const seq = ++loadSeq;
		loading = true;
		loadError = false;
		const params = new URLSearchParams({ limit: String(pageSize), offset: String(offset) });
		if (query.trim()) params.set('search', query.trim());
		if (sort) params.set('ordering', `${sort.descending ? '-' : ''}${sort.key}`);
		for (const [field, values] of Object.entries(filterValues)) {
			for (const entry of values) params.append(entry.param ?? field, entry.value);
		}
		try {
			const res = await fetch(`${endpoint}${endpoint.includes('?') ? '&' : '?'}${params}`, {
				cache: 'no-store'
			});
			if (seq !== loadSeq) return;
			if (!res.ok) throw new Error(`${res.status}`);
			const data = await res.json();
			if (seq !== loadSeq) return;
			const results: Record<string, any>[] = data?.results ?? (Array.isArray(data) ? data : []);
			rows = results.filter((row) => toOption(row) !== undefined);
			count = data?.count ?? results.length;
			for (const { key } of allColumns) {
				if (rows.some((row) => hasValue(row[key]) && cellText(row, key) === '')) {
					unrenderable.add(key);
				}
				if (rows.some((row) => Array.isArray(row[key]))) unsortable.add(key);
			}
		} catch {
			if (seq !== loadSeq) return;
			loadError = true;
			rows = [];
			count = 0;
		} finally {
			if (seq === loadSeq) loading = false;
		}
	}

	function reloadFromStart() {
		offset = 0;
		load();
	}

	function onSearch(value: string) {
		if (view === 'selection') {
			selectionQuery = value;
			return;
		}
		query = value;
		if (debounce) clearTimeout(debounce);
		debounce = setTimeout(reloadFromStart, 250);
	}

	function setView(next: string) {
		view = next === 'selection' ? 'selection' : 'all';
	}

	function onFilterChange(field: string, value: unknown) {
		const entries = (Array.isArray(value) ? value : [value])
			.filter((v) => v !== null && v !== undefined && v !== '')
			.map((v) =>
				typeof v === 'object' && 'value' in v ? (v as FilterEntry) : { value: String(v) }
			);
		const fingerprint = (list: FilterEntry[] = []) =>
			list
				.map((entry) => `${entry.param ?? ''}=${entry.value}`)
				.sort()
				.join('&');
		// The widgets also report on mount: only a real change costs a request.
		if (fingerprint(entries) === fingerprint(filterValues[field])) return;
		filterValues[field] = entries;
		reloadFromStart();
	}

	function resetFilters() {
		filterResetKey++;
		filterValues = {};
		filterForm.form.update((data) => {
			for (const field of filterFields) data[field] = [];
			return data;
		});
		reloadFromStart();
	}

	function toggleSort(key: string) {
		if (unsortable.has(key)) return;
		if (sort?.key !== key) sort = { key, descending: false };
		else if (!sort.descending) sort = { key, descending: true };
		else sort = null;
		reloadFromStart();
	}

	function toggle(row: Record<string, any>) {
		const option = toOption(row);
		if (!option) return;
		const id = String(option.value);
		if (!multiple) {
			// Picking another row replaces the pick; the chip in the toolbar clears it.
			if (draft.has(id)) return;
			draft.clear();
			draft.set(id, option);
		} else if (draft.has(id)) draft.delete(id);
		else draft.set(id, option);
	}

	// The one object a single-select holds.
	const pick = $derived(multiple ? undefined : [...draft.values()][0]);

	const isPicked = (row: Record<string, any>) => draft.has(String(row.id));
	const pageAllPicked = $derived(rows.length > 0 && rows.every(isPicked));

	function togglePage() {
		if (pageAllPicked) rows.forEach((row) => draft.delete(String(row.id)));
		else rows.filter((row) => !isPicked(row)).forEach(toggle);
	}

	const optionLabel = (option: LookupOption) => String(option.translatedLabel ?? option.label);

	const selection = $derived.by(() => {
		const terms = normalizeSearchString(selectionQuery).split(' ').filter(Boolean);
		const all = [...draft.values()].sort((a, b) => optionLabel(a).localeCompare(optionLabel(b)));
		if (terms.length === 0) return all;
		return all.filter((option) => {
			const target = normalizeSearchString(optionLabel(option));
			return terms.every((term) => target.includes(term));
		});
	});

	// Related objects the user cannot read come masked: a hidden value, not an unrenderable one.
	const hasValue = (value: unknown): boolean =>
		Array.isArray(value)
			? value.some(hasValue)
			: value !== null && value !== undefined && value !== '' && !isMaskedPlaceholder(value);

	function cellText(row: Record<string, any>, key: string): string {
		if (key === LABEL_COLUMN) return optionLabel(toOption(row) ?? { value: '', label: '' });
		const value = row[key];
		if (value === null || value === undefined || value === '') return '';
		const one = (item: unknown): string => {
			if (item === null || item === undefined || isMaskedPlaceholder(item)) return '';
			if (typeof item === 'object') {
				const related = item as Record<string, unknown>;
				return String(related.str ?? related.name ?? '');
			}
			if (typeof item === 'boolean') return item ? m.yes() : m.no();
			if (
				typeof item === 'string' &&
				DATE_FIELDS_TO_FORMAT.includes(key) &&
				ISO_8601_REGEX.test(item)
			) {
				return formatDateOrDateTime(item, getLocale()) ?? '';
			}
			if (RAW_TEXT_COLUMNS.includes(key) || key.startsWith('cf__')) return String(item);
			return safeTranslate(String(item));
		};
		if (!Array.isArray(value)) return one(value);
		const parts = value.map(one).filter(Boolean);
		return parts.length > 3
			? `${parts.slice(0, 3).join(', ')} +${parts.length - 3}`
			: parts.join(', ');
	}

	const pageEnd = $derived(Math.min(offset + pageSize, count));
	const hasPrevious = $derived(offset > 0);
	const hasNext = $derived(offset + pageSize < count);

	function previousPage() {
		if (!hasPrevious) return;
		offset = Math.max(0, offset - pageSize);
		load();
	}
	function nextPage() {
		if (!hasNext) return;
		offset += pageSize;
		load();
	}
	function setPageSize(size: number) {
		pageSize = size;
		reloadFromStart();
	}

	// Out of the form this lookup was opened from (it holds a form of its own for
	// the filters), and into the top layer: above any modal the form may sit in.
	// Set while an Escape is spent on a filter dropdown or on the search box.
	let escapeSpent = false;
	let pressedBackdrop = false;

	// Escape closes what is innermost first: an open filter dropdown, then a
	// search text, and only then the lookup with its draft. Listened to in the
	// capture phase, since the dropdown stops the key from bubbling.
	function onEscape(event: KeyboardEvent) {
		if (event.key !== 'Escape') return;
		const target = event.target instanceof HTMLElement ? event.target : null;
		const inOpenDropdown = Boolean(target?.closest('.multiselect.open'));
		const inSearch =
			target instanceof HTMLInputElement && target.type === 'search' && target.value !== '';
		if (!inOpenDropdown && !inSearch) return;
		// Without its default the key does not ask the dialog to close; the flag
		// covers a browser that asks anyway.
		event.preventDefault();
		escapeSpent = true;
		setTimeout(() => (escapeSpent = false));
		if (inSearch) onSearch('');
	}

	const openModal = (dialog: HTMLDialogElement) => {
		const opener = document.activeElement as HTMLElement | null;
		document.body.appendChild(dialog);
		dialog.showModal();
		dialog.addEventListener('keydown', onEscape, true);
		dialog.querySelector<HTMLElement>('input[type="search"]')?.focus();
		return {
			destroy: () => {
				dialog.removeEventListener('keydown', onEscape, true);
				dialog.close();
				dialog.remove();
				opener?.focus();
			}
		};
	};

	load();
</script>

<!-- The wrapper stays where the field is; only the dialog inside it moves to <body>. -->
<span hidden>
	<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
	<dialog
		use:openModal
		aria-label={title}
		data-testid="advanced-lookup"
		oncancel={(e) => {
			e.preventDefault();
			if (!escapeSpent) onClose();
		}}
		onclose={onClose}
		onkeydown={(e) => {
			// Escape closes this dialog only, not the modal the form may sit in.
			if (e.key === 'Escape') e.stopPropagation();
		}}
		onmousedown={(e) => (pressedBackdrop = e.target === e.currentTarget)}
		onclick={(e) => {
			// Selecting text and releasing outside also clicks the dialog itself.
			if (pressedBackdrop && e.target === e.currentTarget) onClose();
		}}
		class="m-auto h-[min(880px,92vh)] max-h-none w-[min(1320px,96vw)] max-w-none flex-col overflow-hidden rounded-xl bg-surface-50-950 p-0 text-inherit shadow-xl backdrop:bg-black/40 open:flex"
	>
		<header class="flex items-center justify-between border-b border-surface-200-800 px-5 py-3">
			<div class="min-w-0">
				<h3 class="truncate text-lg font-medium">{title}</h3>
				<p class="text-sm text-surface-600-400">{m.advancedLookup()}</p>
			</div>
			<button
				type="button"
				aria-label={m.close()}
				class="btn-icon btn-icon-sm cursor-pointer"
				onclick={onClose}
			>
				<i class="fa-solid fa-xmark"></i>
			</button>
		</header>

		<div class="flex items-center gap-2 border-b border-surface-200-800 px-5 py-3 max-md:flex-wrap">
			{#if filterFields.length > 0}
				<button
					type="button"
					class="btn h-9 enabled:cursor-pointer {showFilters && view === 'all'
						? 'preset-filled-primary-500'
						: 'preset-tonal'}"
					aria-pressed={showFilters}
					disabled={view !== 'all'}
					onclick={() => (showFilters = !showFilters)}
				>
					<i class="fa-solid fa-filter mr-2"></i>
					{m.filters()}
					{#if filterCount}<span class="ml-1 text-sm">{filterCount}</span>{/if}
				</button>
			{/if}
			<div class="relative flex-1 max-md:order-last max-md:basis-full">
				<i
					class="fa-solid fa-magnifying-glass absolute left-3 top-1/2 -translate-y-1/2 text-surface-400"
				></i>
				<input
					type="search"
					class="input h-9 pl-9"
					placeholder={m.search()}
					aria-label={m.search()}
					value={view === 'selection' ? selectionQuery : query}
					oninput={(e) => onSearch(e.currentTarget.value)}
				/>
			</div>
			{#if multiple}
				<SegmentedControl
					options={[
						{ value: 'all', label: m.all() },
						{ value: 'selection', label: `${m.advancedLookupSelection()} (${draft.size})` }
					]}
					value={view}
					onChange={setView}
					size="md"
					ariaLabel={m.advancedLookup()}
					class="*:cursor-pointer"
				/>
			{:else if pick}
				<span
					class="chip max-w-[40%] gap-2 preset-tonal-primary"
					title={optionLabel(pick)}
					data-testid="advanced-lookup-pick"
				>
					<i class="fa-solid fa-check" aria-hidden="true"></i>
					<span class="truncate">{optionLabel(pick)}</span>
					{#if clearable}
						<button
							type="button"
							class="cursor-pointer"
							aria-label={m.clearSelection()}
							title={m.clearSelection()}
							onclick={() => draft.clear()}
						>
							<i class="fa-solid fa-xmark" aria-hidden="true"></i>
						</button>
					{/if}
				</span>
			{/if}
		</div>

		<div class="flex min-h-0 flex-1">
			{#if filterFields.length > 0}
				<!-- Kept mounted while collapsed, so the widgets keep what they hold. -->
				<aside
					class="w-72 shrink-0 overflow-y-auto border-r border-surface-200-800 p-3 max-md:w-full"
					hidden={!showFilters || view !== 'all'}
				>
					<SuperForm _form={filterForm} validators={zod(z.object({}))} useFocusTrap={false}>
						{#snippet children({ form })}
							<div class="space-y-2">
								{#each filterFields as field (field)}
									{@const filter = filters[field]}
									{@const FilterComponent = filter.component}
									{#key filterResetKey}
										<FilterComponent
											{form}
											{field}
											{...filter.props}
											fieldContext="filter"
											label={safeTranslate(filter.props?.label ?? field)}
											filterValue={filterValues[field]}
											onChange={(value: unknown) => onFilterChange(field, value)}
										/>
									{/key}
								{/each}
							</div>
							{#if filterCount > 0}
								<div class="flex justify-end pt-3">
									<button
										type="button"
										class="btn cursor-pointer preset-tonal-surface text-sm"
										onclick={resetFilters}
									>
										<i class="fa-solid fa-rotate-left mr-2"></i>
										{m.resetFilters()}
									</button>
								</div>
							{/if}
						{/snippet}
					</SuperForm>
				</aside>
			{/if}

			<div
				class="min-w-0 flex-1 overflow-auto {showFilters && view === 'all' ? 'max-md:hidden' : ''}"
			>
				{#if view === 'selection'}
					{#if selection.length === 0}
						<div class="flex h-full items-center justify-center text-sm text-surface-500">
							{draft.size === 0 ? m.advancedLookupEmptySelection() : m.noResultFound()}
						</div>
					{:else}
						<ul class="divide-y divide-surface-200-800" data-testid="advanced-lookup-selection">
							{#each selection as option (String(option.value))}
								<li class="flex items-center gap-3 px-5 py-2 hover:bg-surface-100-900">
									<span class="min-w-0 flex-1 truncate" title={optionLabel(option)}>
										{optionLabel(option)}
									</span>
									<button
										type="button"
										class="btn-icon btn-icon-sm cursor-pointer text-surface-600-400 hover:text-error-500"
										aria-label="{m.remove()} {optionLabel(option)}"
										title={m.remove()}
										onclick={() => draft.delete(String(option.value))}
									>
										<i class="fa-solid fa-xmark"></i>
									</button>
								</li>
							{/each}
						</ul>
					{/if}
				{:else}
					<!-- Fixed layout: the columns share the width and truncate, so nothing scrolls
					     sideways. Once resized by hand, each has its width and the table their sum. -->
					<table
						class="table-fixed text-sm {columnWidths ? '' : 'w-full max-md:min-w-3xl'}"
						style:width={columnWidths ? `${tableWidth(columnWidths, widthColumns)}px` : undefined}
						style:min-width={columnWidths ? '100%' : undefined}
						data-testid="advanced-lookup-table"
					>
						{#if columnWidths}
							<colgroup>
								{#each widthColumns as key (key)}
									<col style:width={columnStyleWidth(columnWidths, widthColumns, key)} />
								{/each}
							</colgroup>
						{/if}
						<thead class="sticky top-0 z-10 bg-surface-100-900 text-left">
							<tr>
								<th class="w-10 px-3 py-2" data-column={SELECT_COLUMN}>
									{#if multiple}
										<input
											type="checkbox"
											class="checkbox"
											aria-label={m.selectAll()}
											title={m.selectAll()}
											checked={pageAllPicked}
											disabled={rows.length === 0}
											onchange={togglePage}
										/>
									{/if}
								</th>
								{#each columns as column (column.key)}
									<th
										class="relative truncate px-3 py-2 font-semibold {COLUMN_WIDTHS[column.key] ??
											''}"
										data-column={column.key}
										aria-sort={sort?.key === column.key
											? sort.descending
												? 'descending'
												: 'ascending'
											: undefined}
									>
										{#if unsortable.has(column.key)}
											{safeTranslate(column.head)}
										{:else}
											<button
												type="button"
												class="inline-flex cursor-pointer items-center gap-1"
												onclick={() => toggleSort(column.key)}
											>
												{safeTranslate(column.head)}
												{#if sort?.key === column.key}
													<i class="fa-solid fa-arrow-{sort.descending ? 'down' : 'up'} text-xs"
													></i>
												{/if}
											</button>
										{/if}
										<ColumnResizer
											column={column.key}
											label={safeTranslate(column.head)}
											state={columnWidths}
											onChange={onColumnWidths}
										/>
									</th>
								{/each}
							</tr>
						</thead>
						<tbody class={loading ? 'opacity-50' : ''}>
							{#each rows as row (row.id)}
								{@const picked = isPicked(row)}
								<tr
									class="cursor-pointer border-b border-surface-200-800 hover:bg-surface-100-900 {picked
										? 'bg-primary-50-950'
										: ''}"
									onclick={(e) => {
										if (!(e.target instanceof HTMLInputElement)) toggle(row);
									}}
									ondblclick={() => {
										// On a single-select, a double click picks the row and applies it.
										if (multiple) return;
										toggle(row);
										onApply([...draft.values()]);
									}}
								>
									<td class="px-3 py-2">
										<input
											type={multiple ? 'checkbox' : 'radio'}
											class={multiple ? 'checkbox' : 'radio'}
											aria-label={optionLabel(toOption(row) ?? { value: '', label: '' })}
											checked={picked}
											onchange={() => toggle(row)}
										/>
									</td>
									{#each columns as column (column.key)}
										{@const text = cellText(row, column.key)}
										<td class="truncate px-3 py-2" title={text}>{text}</td>
									{/each}
								</tr>
							{/each}
						</tbody>
					</table>
					{#if loadError}
						<div class="flex items-center justify-center p-8 text-sm text-error-500">
							<i class="fa-solid fa-triangle-exclamation mr-2"></i>{m.error()}
						</div>
					{:else if loading && rows.length === 0}
						<div class="flex items-center justify-center p-8 text-surface-500">
							<i class="fa-solid fa-circle-notch fa-spin"></i>
						</div>
					{:else if !loading && rows.length === 0}
						<div class="flex items-center justify-center p-8 text-sm text-surface-500">
							{m.noResultFound()}
						</div>
					{/if}
				{/if}
			</div>
		</div>

		<footer
			class="flex items-center justify-between gap-3 border-t border-surface-200-800 px-5 py-3 text-sm max-md:flex-wrap"
		>
			<span class="flex items-center gap-3 text-surface-600-400">
				{#if view === 'all'}
					<span>
						{count === 0 ? '0' : `${offset + 1}–${pageEnd}`}
						{safeTranslate('of').toLowerCase()}
						{count.toLocaleString()}
					</span>
					<label class="flex items-center gap-2">
						{m.rowsPerPage()}
						<select
							class="select h-8 w-auto py-0"
							value={pageSize}
							onchange={(e) => setPageSize(Number(e.currentTarget.value))}
						>
							{#each PAGE_SIZE_OPTIONS as size}
								<option value={size}>{size}</option>
							{/each}
						</select>
					</label>
					<span class="flex items-center gap-1">
						<button
							type="button"
							aria-label={m.previous()}
							class="btn-icon btn-icon-sm enabled:cursor-pointer"
							disabled={!hasPrevious}
							onclick={previousPage}
						>
							<i class="fa-solid fa-chevron-left"></i>
						</button>
						<button
							type="button"
							aria-label={m.next()}
							class="btn-icon btn-icon-sm enabled:cursor-pointer"
							disabled={!hasNext}
							onclick={nextPage}
						>
							<i class="fa-solid fa-chevron-right"></i>
						</button>
					</span>
				{/if}
			</span>
			<span class="flex items-center gap-3">
				<button type="button" class="btn cursor-pointer preset-tonal" onclick={onClose}>
					{m.cancel()}
				</button>
				<button
					type="button"
					class="btn enabled:cursor-pointer preset-filled-primary-500"
					data-testid="advanced-lookup-apply"
					disabled={!clearable && draft.size === 0}
					onclick={() => onApply([...draft.values()])}
				>
					{m.apply()}{multiple ? ` (${draft.size})` : ''}
				</button>
			</span>
		</footer>
	</dialog>
</span>
