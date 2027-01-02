<script lang="ts">
	import { Popover } from '@skeletonlabs/skeleton-svelte';
	import { run } from 'svelte/legacy';

	import { goto as _goto } from '$app/navigation';
	import { page } from '$app/state';
	import TableRowActions from '#lib/components/TableRowActions/TableRowActions.svelte';
	import { booleanDisplay, isBooleanIneffective } from '#lib/utils/boolean-display.js';
	import {
		DATE_FIELDS_TO_FORMAT,
		ISO_8601_REGEX,
		VULNERABILITY_STATUS_COLORS
	} from '#lib/utils/constants.js';
	import {
		CUSTOM_ACTIONS_COMPONENT,
		getFieldComponentMap,
		isFieldFlagEnabled,
		URL_MODEL_MAP,
		urlModelForDjangoName
	} from '#lib/utils/crud.js';

	// Presentational row weighting, declared per model in listViewFields.rowEmphasis.
	function rowEmphasisClass(row: TableSource): string {
		const config = listViewFields[URLModel]?.rowEmphasis;
		if (!config) return '';
		const expected = 'equals' in config ? config.equals : true;
		return row.meta?.[config.field] === expected ? (config.class ?? 'font-semibold') : '';
	}

	// A filter on a flag-gated field must go away with its flag, like its column does.
	function filtersForActiveFlags(urlModel: string) {
		const filters = listViewFields[urlModel].filters ?? {};
		const flaggedFields = URL_MODEL_MAP[urlModel]?.flaggedFields;
		if (!flaggedFields) return filters;
		const featureFlags = page.data?.featureflags ?? {};
		return Object.fromEntries(
			Object.entries(filters).filter(([field]) => {
				return isFieldFlagEnabled(flaggedFields[field], featureFlags);
			})
		);
	}
	import { safeTranslate, unsafeTranslate } from '#lib/utils/i18n.js';
	import { toCamelCase } from '#lib/utils/locales.js';
	import { onDestroy, onMount, tick, untrack, type Component } from 'svelte';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import { applyUnreadCount } from '#lib/utils/stores.js';

	// Types
	import { browser } from '$app/env';
	import LecChartPreview from '#lib/components/ModelTable/field/LecChartPreview.svelte';
	import MarkdownDescription from '#lib/components/ModelTable/field/MarkdownDescription.svelte';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import SuperForm from '#lib/components/Forms/Form.svelte';
	import type { TableSource } from '#lib/components/ModelTable/types.js';
	import type { ListViewFilterConfig, BatchActionConfig } from '#lib/utils/table.js';
	import { goto, breadcrumbs } from '#lib/utils/breadcrumbs.js';
	import { formatDateOrDateTime } from '#lib/utils/datetime.js';
	import { contextMenuActions, listViewFields, getBatchActions } from '#lib/utils/table.js';
	import { tableFilterStates } from '#lib/utils/stores.js';
	import BatchActionBar from './BatchActionBar.svelte';
	import ColumnSelector from './ColumnSelector.svelte';
	import HexColorPill from './HexColorPill.svelte';
	import type { urlModel } from '#lib/utils/types.js';
	import type { CustomFieldDef } from '#lib/utils/customFields.js';
	import { countMasked, isMaskedPlaceholder } from '#lib/utils/related-visibility.js';
	import { m } from '#paraglide/messages.js';
	import { isBelowMd } from '#lib/utils/viewport.js';
	import { getLocale } from '#paraglide/runtime.js';
	import type { SvelteEvent } from '#lib/utils/types.js';
	import { DataHandler, type State } from '@vincjo/datatables/remote';
	import { defaults, superForm, type SuperValidated } from 'sveltekit-superforms';
	import { zod4 as zod } from 'sveltekit-superforms/adapters';
	import { z } from 'zod';
	import type { FormDataShape } from '#lib/utils/schemas.js';
	import { getParams, loadTableData } from './handler';
	import GroupBySelector from './GroupBySelector.svelte';
	import GroupedRows from './GroupedRows.svelte';
	import Pagination from './Pagination.svelte';
	import RowCount from './RowCount.svelte';
	import RowsPerPage from './RowsPerPage.svelte';
	import Search from './Search.svelte';
	import Th from './Th.svelte';
	import ThFilter from './ThFilter.svelte';
	import {
		canPerformAction,
		canPerformActionOnObject,
		hasPermissionAnywhere
	} from '#lib/utils/access-control.js';
	import { ContextMenu } from 'bits-ui';
	import {
		tableHandlers,
		tableRefreshers,
		tableStates,
		tableColumnStates,
		tableColumnWidths,
		tableGroupStates,
		tableSortStates
	} from '#lib/utils/stores.js';
	import ColumnResizer from '#lib/components/utils/ColumnResizer.svelte';
	import {
		columnStyleWidth,
		parseColumnWidthState,
		tableWidth,
		type ColumnWidthState
	} from '#lib/utils/column-resize.js';
	import DeleteConfirmModal from '#lib/components/Modals/DeleteConfirmModal.svelte';
	import PromptConfirmModal from '#lib/components/Modals/PromptConfirmModal.svelte';
	import {
		getModalStore,
		type ModalStore,
		type ModalComponent,
		type ModalSettings
	} from '#lib/components/Modals/stores.js';

	interface Props {
		// Props
		source?: TableSource;
		interactive?: boolean;
		search?: boolean;
		thFilter?: boolean;
		thFilterFields?: string[];
		rowsPerPage?: boolean;
		rowCount?: boolean;
		pagination?: boolean;
		numberRowsPerPage?: number;
		orderBy?: { identifier: string; direction: 'asc' | 'desc' };
		// Props (styles)
		element?: string;
		text?: string;
		backgroundColor?: string;
		color?: string;
		regionHead?: string;
		regionHeadCell?: string;
		regionBody?: string;
		regionCell?: string;
		regionFoot?: string;
		regionFootCell?: string;
		displayActions?: boolean;
		disableCreate?: boolean;
		disableEdit?: boolean;
		// A model with no edit form can still have a field worth changing in bulk (an
		// inbox's read flag), so this is separable from `disableEdit` -- which it
		// defaults to, leaving existing callers unaffected.
		disableBatchEdit?: boolean;
		/** Columns the backend cannot meaningfully ORDER BY (computed, or stored
		 *  in a shape whose order means nothing), so the header must not offer
		 *  a sort. Defaults to the resolved model's
		 *  `ModelMapEntry.unsortableColumns`, so every caller gets it; pass this
		 *  only to override that per table. */
		unsortableColumns?: string[];
		disableDelete?: boolean;
		disableView?: boolean;
		identifierField?: string;
		deleteForm?: SuperValidated<FormDataShape>;
		URLModel?: urlModel;
		baseEndpoint?: string;
		/** Query appended to every request without becoming part of `baseEndpoint`,
		 *  so the table's own filter state and sort stay keyed to the same table
		 *  while the extra params change. A change refetches. */
		extraParams?: string;
		/** For the only table of a page: its filters go in the URL, as on a list page. */
		syncFiltersToUrl?: boolean;
		/** Cell components for this table only, over the model's defaults. */
		fieldComponents?: Record<string, Component<any>>;
		detailQueryParameter?: string;
		fields?: string[];
		columnStateKey?: string;
		canSelectObject?: boolean;
		overrideFilters?: { [key: string]: any[] };
		defaultFilters?: { [key: string]: any[] };
		hideFilters?: boolean;
		tableFilters?: Record<string, ListViewFilterConfig>;
		/** Custom field definitions of the listed model: `cf__` columns show choice labels from them. */
		customFields?: CustomFieldDef[];
		/** Page-specific filters added to the table's own. */
		extraFilters?: Record<string, ListViewFilterConfig>;
		folderId?: string;
		forcePreventDelete?: boolean;
		forcePreventEdit?: boolean;
		expectedCount?: number;
		loading?: boolean;
		onFilterChange?: (filters: Record<string, any>) => void;
		onQueryChange?: (query: string) => void;
		quickFilters?: import('svelte').Snippet<[{ [key: string]: any }, typeof _form, () => void]>;
		optButton?: import('svelte').Snippet;
		selectButton?: import('svelte').Snippet;
		addButton?: import('svelte').Snippet;
		/** Opens the creation: an empty table then offers it as a button to those who may. */
		onEmptyAdd?: () => void;
		badge?: import('svelte').Snippet<[string, { [key: string]: any }]>;
		actions?: import('svelte').Snippet<[any]>;
		actionsBody?: import('svelte').Snippet;
		actionsHead?: import('svelte').Snippet;
		tail?: import('svelte').Snippet;
		// Table-scoped batch actions merged into the batch bar next to the child
		// model's global batchActions. The caller pre-gates them (DetailView only
		// passes them when the user can change the parent object); this component
		// only applies the disableDelete/disableEdit filters — never the
		// child-model permission filter, which would ask the wrong question for
		// parent_action entries.
		extraBatchActions?: import('#lib/utils/table.js').TableBatchAction[];
	}

	let {
		source = { head: {}, body: [] },
		interactive = true,
		search = true,
		thFilter = false,
		thFilterFields = [],
		rowsPerPage = true,
		rowCount = true,
		pagination = true,
		numberRowsPerPage = $tableStates[page.url.pathname]?.rowsPerPage ?? 10,
		orderBy = undefined,
		element = 'table',
		text = 'text-xs',
		backgroundColor = 'bg-surface-50-950',
		color = '',
		regionHead = '',
		regionHeadCell = 'bg-surface-50-950 text-surface-700-300',
		regionBody = 'bg-surface-50-950',
		regionCell = 'max-w-[65ch] max-h-[8em] overflow-hidden hover:overflow-y-auto compact:overflow-y-auto',
		regionFoot = '',
		regionFootCell = '',
		displayActions = true,
		disableCreate = false,
		disableEdit = false,
		disableBatchEdit = undefined,
		unsortableColumns = undefined,
		disableDelete = false,
		disableView = false,
		identifierField = 'id',
		deleteForm = undefined,
		URLModel = undefined,
		baseEndpoint = `/${URLModel}`,
		extraParams = '',
		syncFiltersToUrl: alwaysSyncFilters = false,
		fieldComponents = {},
		detailQueryParameter = $bindable(),
		fields = [],
		columnStateKey = undefined,
		canSelectObject = false,
		overrideFilters = {},
		defaultFilters = {},
		hideFilters = $bindable(false),
		tableFilters = URLModel &&
		listViewFields[URLModel] &&
		Object.hasOwn(listViewFields[URLModel], 'filters')
			? filtersForActiveFlags(URLModel)
			: {},
		customFields = [],
		extraFilters = {},
		folderId = '',
		forcePreventDelete = false,
		forcePreventEdit = false,
		expectedCount = undefined,
		loading = false,
		onFilterChange = () => {},
		onQueryChange = () => {},
		quickFilters,
		optButton,
		selectButton,
		addButton,
		onEmptyAdd,
		badge,
		actions,
		actionsBody,
		actionsHead,
		tail,
		extraBatchActions = []
	}: Props = $props();

	const modalStore: ModalStore = getModalStore();
	// Null, blank, empty lists, the "--" (Undefined) choice and the not-rated risk level
	// ({name: "--", hexcolor}) all render the same muted placeholder.
	const isEmptyCell = (v: any) =>
		v == null ||
		v === '' ||
		v === '-' ||
		v === '--' ||
		(Array.isArray(v) && v.length === 0) ||
		(typeof v === 'object' && v.hexcolor && (v.name ?? v.str) === '--');

	let model = $derived(URL_MODEL_MAP[URLModel]);
	// Models keeping some fields writable on built-in rows (BUILTIN_EDITABLE_FIELDS).
	const BUILTIN_EDITABLE_URL_MODELS = [
		'terminologies',
		'entities',
		'asset-class',
		'folders',
		'object-classifications'
	];
	// A field's flag(s) can be a single flag name or a list (shown if ANY is on).
	// Hidden only once every listed flag is a known, explicitly-false feature flag.
	function isFieldHiddenByFeatureFlags(
		flaggedFields: Record<string, string | string[]> | undefined,
		key: string
	) {
		if (!flaggedFields || !Object.hasOwn(flaggedFields, key)) return false;
		const flags = ([] as string[]).concat(flaggedFields[key]);
		return flags.every(
			(flag) =>
				Object.hasOwn(page.data?.featureflags ?? {}, flag) &&
				page.data?.featureflags[flag] === false
		);
	}

	const tableSource: TableSource = $derived(
		Object.keys(source.head)
			.filter((key) => !isFieldHiddenByFeatureFlags(model?.flaggedFields, key))
			.reduce(
				(acc, key) => {
					acc.head[key] = source.head[key];
					return acc;
				},
				{ head: {}, body: source.body, meta: source.meta }
			)
	);

	// Column visibility & order, persisted through the column selector.
	const allColumns = $derived(
		Object.entries(tableSource.head).map(([key, label]) => ({ key, label: label as string }))
	);
	const allColumnKeys = $derived(allColumns.map((c) => c.key));
	// A page-provided `fields` curation is the default visible set; otherwise the generic list-view default.
	const defaultColumns = $derived(
		(fields.length > 0
			? fields
			: URLModel && listViewFields[URLModel]?.body
				? listViewFields[URLModel].body
				: allColumnKeys
		).filter((key) => allColumnKeys.includes(key))
	);
	const showColumnSelector = $derived(Boolean(URLModel) && allColumns.length > 1);
	// Persistence key: `columnStateKey` when set, else one key per page route and model.
	const stateKey = $derived(columnStateKey ?? `${page.route.id}|${URLModel}`);
	// Stored choice, with stale keys dropped and a fallback to defaults so a table is never empty.
	const storedColumns = $derived(stateKey ? $tableColumnStates[stateKey] : undefined);
	const sanitizedStored = $derived(storedColumns?.filter((key) => allColumnKeys.includes(key)));
	const visibleColumns = $derived(sanitizedStored?.length ? sanitizedStored : defaultColumns);
	// Groupable without a filter of their own; the label comes from the key.
	const UNFILTERED_GROUPS = ['is_locked'];
	// Embedded tables narrow the list with a query on the model's own endpoint; custom paths can't group.
	const [endpointPath, endpointQuery = ''] = $derived(baseEndpoint.split('?'));
	const groupableFields = $derived(
		showColumnSelector && endpointPath === `/${URLModel}`
			? (listViewFields[URLModel]?.groupBy ?? [])
					.filter((key) => key in tableFilters || UNFILTERED_GROUPS.includes(key))
					.map((key) => ({ key, label: tableFilters[key]?.props?.label ?? key }))
			: []
	);
	const groupBy = $derived(
		($tableGroupStates[stateKey] ?? []).filter((key) =>
			groupableFields.some((field) => field.key === key)
		)
	);
	// A multi-value column stays: the group names only one of its values.
	const MULTI_VALUE_GROUPS = ['owner', 'authors'];
	const ungroupedColumns = $derived(
		visibleColumns.filter((key) => !groupBy.includes(key) || MULTI_VALUE_GROUPS.includes(key))
	);
	// Keys to render, in order. Without the selector, keep natural head order (behaviour unchanged).
	const renderColumnKeys = $derived(
		showColumnSelector
			? ungroupedColumns.length
				? ungroupedColumns
				: visibleColumns
			: allColumnKeys.filter((key) => fields.length === 0 || fields.includes(key))
	);
	$effect(() => {
		if (fields.length > 0 && allColumnKeys.length > 0 && renderColumnKeys.length === 0) {
			console.warn(
				`ModelTable(${URLModel}): none of \`fields\` [${fields.join(', ')}] match source.head keys [${allColumnKeys.join(', ')}] — table will render no columns. Build head with headData().`
			);
		}
	});

	// Order-sensitive so a pure reorder of the default set still persists instead of resetting.
	const sameAsDefault = (cols: string[]) =>
		cols.length === defaultColumns.length && cols.every((key, i) => defaultColumns[i] === key);

	function setVisibleColumns(visible: string[]) {
		if (!stateKey) return;
		const next = { ...$tableColumnStates };
		if (sameAsDefault(visible)) delete next[stateKey];
		else next[stateKey] = visible;
		$tableColumnStates = next;
	}

	function resetColumns() {
		setVisibleColumns(defaultColumns);
		// Their widths go with them.
		onColumnWidths(undefined, true);
	}

	const SELECT_COLUMN = '__select';
	const ACTIONS_COLUMN = '__actions';
	const widthKey = $derived(stateKey);

	// Column widths set by hand, as on list pages. `dragWidths` follows a drag
	// in progress; the widths are saved once it ends.
	let dragWidths: ColumnWidthState | undefined | null = $state(null);
	const columnWidths = $derived(
		// Cards have no columns: the widths are for the table layout only.
		$isBelowMd
			? undefined
			: dragWidths !== null
				? dragWidths
				: parseColumnWidthState($tableColumnWidths[widthKey])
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
	const widthColumns = $derived([
		...(hasBatchActions ? [SELECT_COLUMN] : []),
		...renderColumnKeys,
		...(displayActions ? [ACTIONS_COLUMN] : [])
	]);

	/**
	 * Open the object a row points at, rather than the row itself. Returns true when it
	 * handled the click. The PATCH is fire-and-forget so navigation never waits on it.
	 */
	function followRowNavigation(rowMetaData: Record<string, any>, newTab: boolean): boolean {
		const nav = listViewFields[URLModel]?.rowNavigation;
		if (!nav) return false;

		const marked =
			nav.markField && rowMetaData[nav.markField] === false
				? fetch(`/${URLModel}/${rowMetaData[identifierField]}/${nav.markField}`, {
						method: 'PATCH',
						headers: { 'Content-Type': 'application/json' },
						body: JSON.stringify({ [nav.markField]: true })
					})
						.then((res) => (res.ok ? res.json() : null))
						.then(applyUnreadCount)
						.catch((error) => console.error(`Could not mark ${nav.markField}:`, error))
				: Promise.resolve();

		const targetModel = urlModelForDjangoName(rowMetaData[nav.modelField]);
		const targetId = rowMetaData[nav.idField];
		const path =
			nav.pathByType?.[rowMetaData.type] ??
			(targetModel && targetId ? `/${targetModel}/${targetId}` : undefined);
		if (!path) {
			// Unmapped model, or a target deleted under the row: still counts as read, so
			// only the navigation is skipped. Refetching before the PATCH lands would
			// bring the row back unread.
			marked.finally(() => handler.invalidate());
			return true;
		}

		if (newTab) {
			window.open(path, '_blank', 'noopener');
			marked.finally(() => handler.invalidate());
		} else goto(path, { breadcrumbAction: 'push' });
		return true;
	}

	function onRowClick(event: SvelteEvent<MouseEvent, HTMLTableRowElement>, row: TableSource): void {
		if (!interactive) return;
		event.preventDefault();
		event.stopPropagation();
		const rowMetaData = row.meta;
		if (!rowMetaData[identifierField] || !URLModel) return;

		const newTab = event.metaKey || event.ctrlKey;
		if (followRowNavigation(rowMetaData, newTab)) return;

		const detailURL = `/${URLModel}/${rowMetaData[identifierField]}${detailQueryParameter}`;
		if (newTab) {
			window.open(detailURL, '_blank', 'noopener');
			return;
		}

		const preferredLabel =
			URLModel === 'reference-controls' ? rowMetaData.name || rowMetaData.ref_id : undefined;
		const label =
			preferredLabel ||
			rowMetaData.str ||
			rowMetaData.name ||
			rowMetaData.email ||
			rowMetaData.label ||
			rowMetaData[identifierField];

		goto(detailURL, {
			label,
			breadcrumbAction: 'push'
		});
	}

	detailQueryParameter = detailQueryParameter ? `?${detailQueryParameter}` : '';

	const user = page.data.user;

	const isRelatedField = (fieldName: string): boolean => relatedFieldNames.has(fieldName);
	const nonNavigableRelatedFields = new Set([
		'qualifications',
		'relationship',
		'nature',
		'lifecycle_stage',
		'security_tier'
	]);
	const getRelatedFieldHref = (
		fieldName: string,
		id: string,
		options: { fallbackToDashedField?: boolean } = {}
	): string | undefined => {
		if (nonNavigableRelatedFields.has(fieldName)) return undefined;
		const relatedUrlModel = model?.foreignKeyFields?.find(
			(field) => field.field === fieldName
		)?.urlModel;
		const urlModel =
			relatedUrlModel ?? (options.fallbackToDashedField ? fieldName.replace(/_/g, '-') : undefined);

		if (!urlModel) return undefined;
		return `/${urlModel}/${id}`;
	};

	let classProp = ''; // Replacing $$props.class

	let classesBase = $derived(`${classProp || backgroundColor}`);
	let classesTable = $derived(`${element} ${text} ${color}`);

	const handler = new DataHandler(
		tableSource.body.map((item: Record<string, any>, index: number) => {
			return {
				...item,
				meta: tableSource.meta
					? tableSource.meta.results
						? { ...tableSource.meta.results[index] }
						: { ...tableSource.meta[index] }
					: undefined
			};
		}),
		{
			rowsPerPage: pagination
				? ($tableStates[page.url.pathname]?.rowsPerPage ?? numberRowsPerPage)
				: 0,
			totalRows: source?.meta?.count
		}
	);

	const rows = handler.getRows();
	const tableRowCount = handler.getRowCount();
	const relatedFieldNames = $derived(
		new Set(model?.foreignKeyFields?.map((field) => field.field) ?? [])
	);
	const hiddenRowCount = $derived(typeof expectedCount === 'number' ? expectedCount : 0);

	// A table handed its rows up front has no model or endpoint ("/undefined"): the
	// remote handler would poll it and clear the seeded rows. A bare baseEndpoint is
	// still remote.
	const hasRemoteSource = Boolean(URLModel) || baseEndpoint !== '/undefined';

	if (hasRemoteSource) $tableHandlers[baseEndpoint] = handler;
	onDestroy(() => {
		// A newer table may already own this endpoint.
		tableHandlers.update((h) => {
			if (h[baseEndpoint] === handler) delete h[baseEndpoint];
			return h;
		});
	});

	const toastStore = getToastStore();

	// Rows arrive from the API, so on a slow connection an empty table would
	// otherwise be indistinguishable from a table with no data loaded. Requests
	// can overlap (search, sort, filters), so count them rather than flag them,
	// and only show placeholders until the first page has landed: a later
	// refetch keeps the previous rows on screen.
	let inFlight = $state(0);
	let hasLoadedOnce = $state(false);
	let loadFailed = $state(false);
	// A remote table is "fetching" until its first page lands (not only while a request is
	// in flight): otherwise it flashes empty headers before the first request starts. A failed
	// first request only ends the skeleton once no retry is still pending.
	const isFetching = $derived(hasRemoteSource && !hasLoadedOnce && (!loadFailed || inFlight > 0));
	let groupQuery = $state('');
	let groupVersion = $state(0);

	function notifyLoadError(error: unknown) {
		console.error(error);
		toastStore.trigger({ message: m.anErrorOccurred(), preset: 'error' });
	}

	async function loadGroups(field: string, query: string) {
		try {
			const res = await fetch(`${endpointPath}/group-counts?group_by=${field}&${query}`);
			if (!res.ok) throw new Error(`Failed to group ${URLModel}: ${res.status}`);
			return (await res.json()).results;
		} catch (error) {
			notifyLoadError(error);
			return null;
		}
	}

	async function loadGroupRows(query: string, offset: number, limit: number) {
		let total = 0;
		let failed = false;
		const rows = await loadTableData({
			state: {
				offset,
				rowsPerPage: limit,
				setTotalRows: (value: number) => (total = value)
			} as State,
			URLModel,
			endpoint: `${endpointPath}?${query}`,
			fields: { head: allColumnKeys, body: allColumnKeys },
			featureFlags: page.data?.featureflags,
			customFields,
			onError: (error) => {
				failed = true;
				notifyLoadError(error);
			}
		});
		return { rows: rows ?? [], total, failed };
	}

	let currentLoad: Promise<any[]> = Promise.resolve([]);
	// Requests can land out of order: only the latest one may fill the table.
	let latestLoad = 0;

	if (hasRemoteSource) {
		// The trigger handler calls our reload synchronously before its first
		// await, so once invalidate() returns, currentLoad is the new request.
		$tableRefreshers[baseEndpoint] = () => {
			handler.invalidate();
			return currentLoad;
		};
		handler.onChange((state: State) => {
			const query = getParams(state);
			query.delete('offset');
			query.delete('limit');
			onQueryChange(query.toString());
			groupQuery = [endpointQuery, query.toString(), extraParams].filter(Boolean).join('&');
			groupVersion += 1;
			inFlight += 1;
			const request = ++latestLoad;
			// Per request, so a failure cannot mask a success that overlapped it.
			let failed = false;
			currentLoad = loadTableData({
				state: {
					...state,
					setTotalRows: (value) => {
						if (request === latestLoad) state.setTotalRows(value);
					}
				},
				URLModel,
				endpoint: withExtraParams(baseEndpoint, extraParams),
				fields:
					showColumnSelector && allColumnKeys.length > 0
						? { head: allColumnKeys, body: allColumnKeys }
						: fields.length > 0
							? { head: fields, body: fields }
							: {
									head:
										typeof tableSource.head[0] === 'string'
											? Object.values(tableSource.head)
											: Object.keys(tableSource.head),
									body:
										typeof tableSource.body[0] === 'string'
											? Object.values(tableSource.body)
											: Object.keys(tableSource.body)
								},
				featureFlags: page.data?.featureflags,
				customFields,
				onError: (error) => {
					failed = true;
					notifyLoadError(error);
				}
			}).finally(() => {
				inFlight -= 1;
				if (request !== latestLoad) return;
				if (!failed) hasLoadedOnce = true;
				// The latest request decides: a failed search must not read as an empty result.
				loadFailed = failed;
			});
			// The handler keeps its rows when it is handed nothing.
			return currentLoad.then((rows) => (request === latestLoad ? rows : undefined));
		});
	}

	function withExtraParams(endpoint: string, params: string) {
		if (!params) return endpoint;
		return `${endpoint}${endpoint.includes('?') ? '&' : '?'}${params}`;
	}

	let previousExtraParams = extraParams;
	$effect(() => {
		if (extraParams === previousExtraParams) return;
		previousExtraParams = extraParams;
		// New params mean a new row set: start from its first page.
		if (hasRemoteSource)
			untrack(() => {
				handler.setPage(1);
				handler.invalidate();
			});
	});

	function applySavedSort() {
		const saved = $tableSortStates[filterStoreKey];
		const sort = saved ? { identifier: saved.orderBy, direction: saved.direction } : orderBy;
		if (!sort) handler.getSort().set({});
		else if (sort.direction === 'asc') handler.sortAsc(sort.identifier);
		else handler.sortDesc(sort.identifier);
	}

	onMount(() => {
		applySavedSort();
		const unsubscribeSort = handler.getSort().subscribe(({ orderBy: key, direction }) => {
			if (!key || !direction) return;
			const next = { ...$tableSortStates };
			if (key === orderBy?.identifier && direction === orderBy?.direction) {
				if (!(filterStoreKey in next)) return;
				delete next[filterStoreKey];
			} else {
				next[filterStoreKey] = { orderBy: String(key), direction };
			}
			$tableSortStates = next;
		});
		return () => {
			unsubscribeSort();
			if (hasRemoteSource)
				tableRefreshers.update((r) => {
					delete r[baseEndpoint];
					return r;
				});
		};
	});

	const actionsURLModel = URLModel;
	const preventDelete = (row: TableSource) =>
		(actionsURLModel === 'stored-libraries' && (row?.meta?.builtin || row?.meta?.is_loaded)) ||
		(!URLModel?.includes('libraries') && Object.hasOwn(row?.meta, 'urn') && row?.meta?.urn) ||
		row?.meta?.builtin ||
		(URLModel?.includes('campaigns') && row?.meta?.compliance_assessments?.length > 0) ||
		(Object.hasOwn(row?.meta, 'reference_count') && row?.meta?.reference_count > 0) ||
		['severity_changed', 'status_changed'].includes(row?.meta?.entry_type) ||
		forcePreventDelete;
	const preventEdit = (row: TableSource) =>
		(row?.meta?.builtin && !BUILTIN_EDITABLE_URL_MODELS.includes(URLModel)) || forcePreventEdit;
	const tableURLModel = URLModel;

	let contextMenuOpenRow: TableSource | undefined = $state(undefined);

	const filters = $derived({ ...(source?.filters ?? tableFilters), ...extraFilters });
	const filteredFields = $derived(Object.keys(filters));
	// A filter emits one query param per key by default; `params` lets one widget drive several
	// (a date range emits both bounds).
	const paramsOf = (field: string): string[] => filters[field]?.params ?? [field];
	// Standalone list pages only: sync filters with the URL.
	const isStandaloneTable = $derived(hasRemoteSource && baseEndpoint === `/${URLModel}`);

	// Embedded tables share the page URL with sibling tables (DetailView keeps
	// visited tabs mounted) and their filter names overlap (status, owner, ...):
	// syncing them would leak one table's filters into another. They persist
	// through the filter store only.
	const syncFiltersToUrl = $derived(isStandaloneTable || alwaysSyncFilters);
	// Unique per parent object + tab (baseEndpoint carries the parent id).
	// $derived so it updates when this instance is reused for a different
	// object (DetailView.svelte keys tabs by model name, not by parent id).
	const filterStoreKey = $derived(`${page.url.pathname}::${baseEndpoint}`);
	// Order-insensitive fingerprint of one field's selection. Values are
	// `{ value, param? }` objects or bare strings (defaultFilters allows both).
	const filterFingerprint = (field: string, values: any[] = []) =>
		values
			.map((v) =>
				typeof v === 'object' && v !== null ? `${v.param ?? field}=${v.value}` : `${field}=${v}`
			)
			.sort()
			.join('&');

	const isDefaultFilterState = (state: Record<string, any[]>) =>
		filteredFields.every(
			(field) =>
				filterFingerprint(field, state[field]) === filterFingerprint(field, defaultFilters[field])
		);

	function seedFilterValues() {
		const stored = $tableFilterStates[filterStoreKey] ?? {};
		const urlParams = syncFiltersToUrl ? page.url.searchParams : new URLSearchParams();
		// Check if any filter-related URL params exist
		const hasUrlFilterParams = filteredFields.some((field) =>
			paramsOf(field).some((param: string) => urlParams.getAll(param).length > 0)
		);
		return Object.fromEntries(
			filteredFields.map((field: string) => {
				const urlValues = paramsOf(field).flatMap((param: string) =>
					urlParams.getAll(param).map((value) => ({ value, param }))
				);
				if (urlValues.length > 0) return [field, urlValues];
				// Restore persisted filters only when no URL filter params exist at all
				if (!hasUrlFilterParams && field in stored) {
					return [field, stored[field] ?? []];
				}
				const defaultValue = defaultFilters[field] || [];
				return [field, defaultValue];
			})
		);
	}

	const filterValues: { [key: string]: any } = $state(seedFilterValues());
	$effect(() => onFilterChange(filterValues));

	run(() => {
		hideFilters = hideFilters || !Object.entries(filters).some(([_, filter]) => !filter?.hide);
	});

	const filterInitialData: Record<string, string[]> = {};
	// convert URL search params (standalone only) and seeded filters to filter initial data
	for (const [key, value] of syncFiltersToUrl ? page.url.searchParams : []) {
		filterInitialData[key] ??= [];
		filterInitialData[key].push(value);
	}
	// Add default filter values if no URL params exist for that field
	for (const field of filteredFields) {
		if (!filterInitialData[field] && filterValues[field]?.length > 0) {
			filterInitialData[field] = filterValues[field].map((v: Record<string, any>) => v.value);
		}
	}
	const zodFiltersObject = {};
	Object.keys(filters).forEach((k) => {
		zodFiltersObject[k] = z.array(z.string()).optional().nullable();
	});
	const _form = superForm(defaults(filterInitialData, zod(z.object(zodFiltersObject))), {
		SPA: true,
		validators: zod(z.object(zodFiltersObject)),
		dataType: 'json',
		invalidateAll: false,
		applyAction: false,
		resetForm: false,
		taintedMessage: false,
		validationMethod: 'auto'
	});

	// Reseed + sync/persist in one effect: a scope change (instance reused for
	// a different object) must finish reseeding before anything is written
	// under the new key -- two separate effects can't guarantee that order.
	let previousFilterStoreKey = filterStoreKey;
	$effect(() => {
		// Rerun (and refetch) when the page reloads its data
		page.data;
		if (filterStoreKey !== previousFilterStoreKey) {
			previousFilterStoreKey = filterStoreKey;
			untrack(applySavedSort);
			const fresh = untrack(seedFilterValues);
			Object.assign(filterValues, fresh);
			_form.form.update((data) => ({
				...data,
				...Object.fromEntries(
					Object.entries(fresh).map(([f, v]) => [f, (v ?? []).map((x: any) => x.value)])
				)
			}));
		}

		// untracked: the shallow goto below swaps page.url, which must not rerun this effect
		const url = syncFiltersToUrl ? new URL(untrack(() => page.url.href)) : null;
		for (const field of filteredFields) {
			const finalFilterValue = overrideFilters[field] || filterValues[field] || [];

			const buckets: Record<string, any> = Object.fromEntries(
				paramsOf(field).map((param: string) => [param, []])
			);
			for (const v of finalFilterValue) {
				(buckets[v.param ?? field] ??= []).push(v.value);
			}
			for (const [param, values] of Object.entries(buckets)) {
				handler.filter(values, param);
				if (!url) continue;
				url.searchParams.delete(param);
				values.forEach((value: string) => url.searchParams.append(param, value));
			}
		}
		if (url) {
			if (url.href !== untrack(() => page.url.href)) {
				_goto(url, { shallow: true, replace: true, state: untrack(() => page.state) });
			}
			// Sync the current crumb's href with the new filter query.
			breadcrumbs.update((crumbs) => {
				if (crumbs.length < 2) return crumbs;
				const last = crumbs[crumbs.length - 1];
				const lastPath = last.href?.split('?')[0];
				if (lastPath !== url.pathname) return crumbs;
				const newHref = url.pathname + url.search;
				if (last.href === newHref) return crumbs;
				const next = crumbs.slice();
				next[next.length - 1] = { ...last, href: newHref };
				return next;
			});
		}
		// untracked so resetFilters can delete the entry without retriggering us.
		// A default selection isn't stored: seeding falls back to defaultFilters
		// anyway, so untouched tables leave no entry behind in localStorage.
		untrack(() => {
			if (!isDefaultFilterState(filterValues)) {
				$tableFilterStates[filterStoreKey] = { ...filterValues };
			} else if (filterStoreKey in $tableFilterStates) {
				const next = { ...$tableFilterStates };
				delete next[filterStoreKey];
				$tableFilterStates = next;
			}
		});
		if (hasRemoteSource)
			setTimeout(() => {
				handler.invalidate();
			}, 10);
	});

	// Refetch when the page reloads its data (navigation, refreshAll(), form actions).
	// Standalone tables get this from the filter effect above; embedded ones don't sync
	// filters, so track it here. page.data, not page.url: the filter-syncing shallow goto
	// also swaps page.url.
	let pageDataSeen = false;
	$effect(() => {
		page.data;
		if (!pageDataSeen) return void (pageDataSeen = true);
		if (hasRemoteSource && !syncFiltersToUrl) untrack(() => handler.invalidate());
	});

	$effect(() => {
		if (hasRemoteSource && page.form?.form?.posted && page.form?.form?.valid) {
			console.debug('Form posted, invalidating table');
			// untracked: the reload writes inFlight, which would retrigger this effect
			untrack(() => handler.invalidate());
		}
	});

	let fieldComponentMap = $derived({ ...getFieldComponentMap(URLModel), ...fieldComponents });
	let canCreateObject = $derived(
		model
			? page.params.id
				? canPerformAction({
						user,
						action: 'add',
						model: model.name,
						domain:
							folderId ||
							page.data?.data?.folder?.id ||
							page.data?.data?.folder ||
							page.params.id ||
							user.root_folder_id
					})
				: hasPermissionAnywhere(user, `add_${model.name}`)
			: false
	);
	// Library-managed content: authored in the library builder, never from the table.
	const LIBRARY_MANAGED_URL_MODELS = ['quick-forms'];
	const showCreate = $derived(
		canCreateObject && !disableCreate && !LIBRARY_MANAGED_URL_MODELS.includes(URLModel)
	);
	let contextMenuCanEditObject = $derived(
		(model
			? canPerformActionOnObject({
					user,
					action: 'change',
					model: model.name,
					object: contextMenuOpenRow?.meta
				})
			: false) &&
			(!(contextMenuOpenRow?.meta.builtin || contextMenuOpenRow?.meta.urn) ||
				BUILTIN_EDITABLE_URL_MODELS.includes(URLModel))
	);

	let contextMenuDisplayEdit = $derived(
		contextMenuCanEditObject &&
			URLModel &&
			!disableEdit &&
			!['frameworks', 'risk-matrices', 'ebios-rm', ...LIBRARY_MANAGED_URL_MODELS].includes(URLModel)
	);

	// The context menu ignored disableEdit/disableView entirely, so a model that
	// suppressed them in the row actions still offered them on right-click. View
	// matches TableRowActions: builtin/urn restricts editing, never reading.
	let contextMenuDisplayView = $derived(!disableView);

	let contextMenuCanDeleteObject = $derived(
		!preventDelete(contextMenuOpenRow ?? { head: {}, body: [], meta: [] }) &&
			(model
				? canPerformActionOnObject({
						user,
						action: 'delete',
						model: model.name,
						object: contextMenuOpenRow?.meta
					})
				: false)
	);

	let contextMenuDisplayDelete = $derived(
		!disableDelete && contextMenuCanDeleteObject && deleteForm !== undefined
	);

	function contextMenuModalConfirmDelete(
		id: string,
		row: { [key: string]: string | number | boolean | null }
	): void {
		const modalComponent: ModalComponent = {
			ref: DeleteConfirmModal,
			props: { _form: deleteForm, id, debug: false, URLModel }
		};
		const name =
			URLModel === 'users' && row.first_name
				? `${row.first_name} ${row.last_name} (${row.email})`
				: (row.name ?? row.meta?.str ?? Object.values(row)[0]);

		const body =
			URLModel === 'users'
				? m.deleteUserMessage({ name: name as string })
				: m.deleteModalMessage({ name: name as string });
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			title: m.deleteModalTitle(),
			body
		};
		modalStore.trigger(modal);
	}

	function contextMenuPromptModalConfirmDelete(
		id: string,
		row: { [key: string]: string | number | boolean | null }
	): void {
		const modalComponent: ModalComponent = {
			ref: PromptConfirmModal,
			props: {
				_form: deleteForm,
				id,
				debug: false,
				URLModel,
				formAction: '?/delete'
			}
		};
		const name =
			URLModel === 'users' && row.first_name
				? `${row.first_name} ${row.last_name} (${row.email})`
				: (row.name ?? Object.values(row)[0]);

		const body =
			URLModel === 'users'
				? m.deleteUserMessage({ name: name as string })
				: m.deleteModalMessage({ name: name as string });
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			title: m.deleteModalTitle(),
			body
		};
		modalStore.trigger(modal);
	}

	let filterCount = $derived(
		filteredFields?.reduce((acc, field) => acc + filterValues?.[field]?.length, 0)
	);

	// Bumped on reset so filters holding their own state (date ranges) remount cleared.
	let filterResetKey = $state(0);

	async function resetFilters() {
		filterResetKey++;
		for (const field of filteredFields) {
			const defaultValue = defaultFilters[field] ?? [];
			filterValues[field] = Array.isArray(defaultValue)
				? defaultValue.map((v: { value: string }) => ({ ...v }))
				: [];
		}
		_form.form.update((data) => {
			for (const field of filteredFields) {
				const dv = defaultFilters[field];
				data[field] = Array.isArray(dv) ? dv.map((v: any) => v.value ?? v) : [];
			}
			return data;
		});
		await tick();
		const next = { ...$tableFilterStates };
		delete next[filterStoreKey];
		$tableFilterStates = next;
		if (!(filterStoreKey in $tableSortStates)) return;
		const nextSort = { ...$tableSortStates };
		delete nextSort[filterStoreKey];
		$tableSortStates = nextSort;
		applySavedSort();
		handler.invalidate();
	}

	// preset-tonal-surface matches the striped rows and vanishes on every other one.
	const NEUTRAL_STATUS_PRESET = 'bg-surface-300-700 text-surface-900-100';
	const APPLIED_CONTROL_STATUS_PRESETS: Record<string, string> = {
		to_do: 'preset-tonal-primary',
		in_progress: 'preset-tonal-warning',
		on_hold: 'preset-tonal-secondary',
		active: 'preset-tonal-success',
		degraded: 'preset-tonal-error',
		deprecated: NEUTRAL_STATUS_PRESET
	};
	// Status column badges, by meaning: every model's status choices land in one tone.
	const STATUS_TONES: Record<string, string[]> = {
		'preset-tonal-success': [
			'done',
			'approved',
			'achieved',
			'completed',
			'succeeded',
			'resolved',
			'closed',
			'published',
			'validated',
			'accepted',
			'fixed',
			'mitigated',
			'indexed',
			'parsed',
			'not_exploitable',
			'unaffected',
			'privacy_approved',
			'privacy_closed'
		],
		'preset-tonal-error': [
			'missing',
			'rejected',
			'expired',
			'failed',
			'error',
			'exploitable',
			'terminated'
		],
		'preset-tonal-warning': [
			'ongoing',
			'running',
			'processing',
			'parsing',
			'retrying',
			'waiting',
			'queued',
			'stale',
			'potential',
			'change_requested',
			'changes_requested',
			'privacy_under_investigation'
		],
		'preset-tonal-secondary': [
			'in_review',
			'submitted',
			'pending',
			'confirmed',
			'assigned',
			'privacy_in_review'
		],
		'preset-tonal-primary': [
			'planned',
			'new',
			'identified',
			'privacy_discovered',
			'privacy_authority_notified',
			'privacy_subjects_notified'
		]
	};
	const STATUS_PRESETS: Record<string, string> = {
		...Object.fromEntries(
			Object.entries(STATUS_TONES).flatMap(([tone, values]) => values.map((v) => [v, tone]))
		),
		...APPLIED_CONTROL_STATUS_PRESETS
	};
	// Keyed on the Django labels, which are untranslated: the more favourable, the greener.
	const LEVEL_PRESETS: Record<string, Record<string, string>> = {
		control_impact: {
			'Very Low': NEUTRAL_STATUS_PRESET,
			Low: NEUTRAL_STATUS_PRESET,
			Medium: 'preset-tonal-primary',
			High: 'preset-tonal-success',
			'Very High': 'preset-tonal-success'
		},
		effort: {
			'Extra Small': 'preset-tonal-success',
			Small: 'preset-tonal-success',
			Medium: 'preset-tonal-primary',
			Large: 'preset-tonal-warning',
			'Extra Large': 'preset-tonal-warning'
		}
	};
	// Same flag tones as the detail view.
	const PRIORITY_FLAGS: Record<string, string> = {
		'1': 'text-red-500',
		'2': 'text-orange-500',
		'3': 'text-blue-500',
		'4': 'text-surface-600-400'
	};

	const tail_render = $derived(tail);

	// Multi-value columns that should not be sortable
	const MULTI_VALUE_COLUMNS = [
		'owner',
		'filtering_labels',
		'linked_models',
		'threats',
		'assets',
		'applied_controls',
		'existing_applied_controls',
		'evidences',
		'qualifications',
		'user_groups'
	];

	const isUnsortableColumn = (key: string): boolean => {
		return (
			MULTI_VALUE_COLUMNS.includes(key) ||
			(unsortableColumns ?? model?.unsortableColumns ?? []).includes(key) ||
			(tableSource.body.length > 0 && Array.isArray(tableSource.body[0][key]))
		);
	};

	// Helper function to convert linked_models snake_case to camelCase for translation
	const convertLinkedModelName = (snakeCaseName: string): string => {
		const mapping: Record<string, string> = {
			// Validation flows
			compliance_assessments: 'complianceAssessments',
			risk_assessments: 'riskAssessments',
			business_impact_analysis: 'businessImpactAnalysis',
			crq_studies: 'quantitativeRiskStudies',
			ebios_studies: 'ebiosRMStudies',
			entity_assessments: 'entityAssessments',
			findings_assessments: 'findingsAssessments',
			evidences: 'evidences',
			security_exceptions: 'securityExceptions',
			policies: 'policies',
			// Applied controls
			requirement_assessments: 'requirementAssessments',
			risk_scenarios: 'riskScenarios',
			risk_scenarios_e: 'riskScenariosExisting',
			findings: 'findings',
			vulnerabilities: 'vulnerabilities',
			stakeholders: 'stakeholders',
			processings: 'processings',
			data_breaches_remediated: 'dataBreaches',
			quantitative_risk_hypotheses_existing: 'crqHypothesesExisting',
			quantitative_risk_hypotheses_added: 'crqHypothesesAdded',
			quantitative_risk_hypotheses_removed: 'crqHypothesesRemoved',
			assetassessment: 'assetAssessments',
			task_templates: 'taskTemplates',
			comments: 'comments'
		};
		return mapping[snakeCaseName] || snakeCaseName;
	};

	let openState = $state(false);
	// Popover.Content renders while closed and every filter widget fetches its
	// options on mount, so keep them out of the tree until the first open. Kept
	// once mounted so reopening does not refetch.
	let filtersMounted = $state(false);
	$effect(() => {
		if (openState) filtersMounted = true;
	});

	// Search state lifted here so it survives BatchActionBar show/hide cycles
	let searchValue = $state('');
	const headerFilters: Record<string, string> = $state({});

	const isNarrowed = $derived(
		Boolean(searchValue) ||
			Object.values(headerFilters).some(Boolean) ||
			filteredFields.some((field) => filterValues[field]?.length > 0)
	);

	// Unlike a reset, default filters go too: they may be what hides the rows.
	function clearFilters() {
		filterResetKey++;
		for (const field of filteredFields) filterValues[field] = [];
		_form.form.update((data) => ({
			...data,
			...Object.fromEntries(filteredFields.map((field) => [field, []]))
		}));
		for (const field of Object.keys(headerFilters)) {
			headerFilters[field] = '';
			handler.filter('', field);
		}
		searchValue = '';
		handler.search('');
		handler.invalidate();
	}

	// Batch selection state
	let selectedIds: Set<string> = $state(new Set());

	// Below md a card shows the first fields only; the rest open per card.
	const CARD_FIELD_COUNT = 4;
	// Fields that read as the title of a card without their label, best first.
	const CARD_TITLE_FIELDS = ['name', 'str', 'title', 'display_title', 'label', 'email', 'ref_id'];
	let expandedCards: Set<string | number> = $state(new Set());

	/** Title of a card, the ref_id shown beside it, and the fields shown while it is closed. */
	function cardLayout(row: Record<string, any>) {
		// A cell with its own component can show something for an empty value, except Markdown.
		const filled = renderColumnKeys.filter(
			(key: string) =>
				(fieldComponentMap[key] && fieldComponentMap[key] !== MarkdownDescription) ||
				key === 'last_assessment_status' ||
				!isEmptyCell(row[key])
		);
		const title = CARD_TITLE_FIELDS.find((key) => filled.includes(key) && !isEmptyCell(row[key]));
		const ref = title !== 'ref_id' && filled.includes('ref_id') ? 'ref_id' : undefined;
		const shown = [...new Set([title, ref, ...filled])]
			.filter((key) => key !== undefined)
			.slice(0, CARD_FIELD_COUNT);
		return { title, ref, shown };
	}

	function toggleCard(cardKey: string | number) {
		const next = new Set(expandedCards);
		if (!next.delete(cardKey)) next.add(cardKey);
		expandedCards = next;
	}

	const noBatchFieldEdit = $derived(disableBatchEdit ?? disableEdit);

	const currentBatchActions: BatchActionConfig[] = $derived(
		URLModel && model
			? getBatchActions(URLModel, page.data?.featureflags ?? {}).filter(
					(a) =>
						(!a.adminOnly || user?.is_admin) &&
						(a.type === 'delete'
							? !disableDelete && hasPermissionAnywhere(user, `delete_${model.name}`)
							: !noBatchFieldEdit && hasPermissionAnywhere(user, `change_${model.name}`))
				)
			: []
	);
	// Table-scoped extras are pre-gated by the caller (change on the parent);
	// only the lock/disable filters apply here — the child-model permission
	// filter above would ask the wrong question for parent_action entries.
	const extraActions = $derived(
		extraBatchActions.filter((a) => (a.type === 'delete' ? !disableDelete : !noBatchFieldEdit))
	);

	const allBatchActions = $derived([...currentBatchActions, ...extraActions]);
	const hasBatchActions = $derived(
		(currentBatchActions.length > 0 && deleteForm !== undefined) || extraActions.length > 0
	);

	// The batch endpoint refuses every builtin object, so offering one for selection
	// can only end in a per-row failure the caller could do nothing about.
	function isRowSelectable(row: { meta?: { id?: string; builtin?: boolean } }): boolean {
		return Boolean(row?.meta?.id) && !row.meta?.builtin;
	}

	const selectableRowIds = $derived(
		$rows.filter(isRowSelectable).map((r: any) => r.meta.id as string)
	);

	let selectAllChecked = $derived(
		selectableRowIds.length > 0 && selectableRowIds.every((id) => selectedIds.has(id))
	);

	function toggleRowSelection(id: string) {
		const next = new Set(selectedIds);
		if (next.has(id)) {
			next.delete(id);
		} else {
			next.add(id);
		}
		selectedIds = next;
	}

	function toggleSelectAll() {
		selectedIds = selectAllChecked ? new Set() : new Set(selectableRowIds);
	}

	function clearSelection() {
		selectedIds = new Set();
	}

	// Clear selection when rows change (page/filter change)
	let previousRowSignature = '';
	$effect(() => {
		const sig = [groupBy, groupQuery, groupVersion, ...$rows.map((r: any) => r.meta?.id)].join(',');
		if (previousRowSignature && sig !== previousRowSignature) {
			selectedIds = new Set();
			expandedCards = new Set();
		}
		previousRowSignature = sig;
	});

	let tableWrapEl: HTMLElement | undefined = $state();

	// iOS has no contextmenu event: a kebab button (below md) opens the same row menu by
	// replaying a contextmenu event at the button, so the existing menu handler is reused.
	let hasContextMenu = $derived(
		!disableView ||
			!disableEdit ||
			!disableDelete ||
			(!!URLModel && Object.hasOwn(contextMenuActions, URLModel))
	);
	/** Below md the filters scroll in their popover, which clips an open choice list: bring its field to the top. */
	async function revealFilterOptions(e: MouseEvent) {
		if (!$isBelowMd) return;
		const popover = e.currentTarget as HTMLElement;
		await tick();
		const field = popover.querySelector('ul.options:not(.hidden)')?.parentElement;
		if (!field) return;
		// Leaves room for the label above the field.
		popover.scrollTop +=
			field.getBoundingClientRect().top - popover.getBoundingClientRect().top - 36;
	}
	function openRowMenu(e: MouseEvent, row: any) {
		e.stopPropagation();
		contextMenuOpenRow = row;
		const rect = (e.currentTarget as HTMLElement).getBoundingClientRect();
		e.currentTarget?.dispatchEvent(
			new MouseEvent('contextmenu', {
				bubbles: true,
				cancelable: true,
				clientX: rect.left + rect.width / 2,
				clientY: rect.bottom
			})
		);
	}

	const refPrefix = (key: string, val: { ref_id?: string; str?: string }) => {
		const name = val.str ?? '';
		const named =
			!!val.ref_id && name.startsWith(val.ref_id) && !/[\w-]/.test(name.charAt(val.ref_id.length));
		return key === 'applied_controls' && val.ref_id && !named ? `${val.ref_id} - ` : '';
	};
</script>

<div class="card w-full {classesBase}" bind:this={tableWrapEl}>
	<header class="flex flex-wrap items-center justify-between gap-2 px-2 py-1.5 min-h-16">
		{#if hasBatchActions && selectedIds.size > 0}
			<BatchActionBar
				{selectedIds}
				actions={allBatchActions}
				{URLModel}
				{handler}
				onClearSelection={clearSelection}
			/>
		{:else}
			{#if !hideFilters}
				<Popover
					open={openState}
					onOpenChange={(e) => (openState = e.open)}
					positioning={{ placement: 'bottom-start' }}
					autoFocus={false}
					onPointerDownOutside={() => (openState = false)}
					closeOnInteractOutside={false}
				>
					<Popover.Trigger
						class="btn preset-filled-primary-500 h-9 inline-flex items-center compact:h-11 compact:min-w-11"
					>
						<i class="fa-solid fa-filter mr-2"></i>
						{m.filters()}
						{#if filterCount}
							<span class="text-sm">{filterCount}</span>
						{/if}
					</Popover.Trigger>
					<Popover.Positioner class="z-50!">
						<Popover.Content
							class="card p-2 bg-surface-50-950 max-w-lg shadow-lg space-y-2 border border-surface-200-800 compact:max-w-[calc(100vw-1rem)] compact:max-h-[70dvh] compact:overflow-y-auto compact:has-[ul.options:not(.hidden)]:h-[70dvh]"
							onclick={revealFilterOptions}
						>
							{#if filtersMounted}
								<SuperForm {_form} validators={zod(z.object({}))}>
									{#snippet children({ form })}
										{#each filteredFields as field}
											{#if filters[field]?.component}
												{@const FilterComponent = filters[field].component}
												{#key filterResetKey}
													<FilterComponent
														{form}
														{field}
														{...filters[field].props}
														fieldContext="filter"
														label={safeTranslate(filters[field].props?.label)}
														filterValue={filterValues[field]}
														onChange={(value) => {
															const arrayValue = Array.isArray(value) ? value : [value];
															const sanitizedArrayValue = arrayValue.filter(
																(v) => v !== null && v !== undefined && v !== ''
															);

															filterValues[field] = sanitizedArrayValue.map((v) =>
																typeof v === 'object' && v !== null && 'value' in v
																	? v
																	: { value: v }
															);
														}}
													/>
												{/key}
											{/if}
										{/each}
										{#if filterCount > 0 || filterStoreKey in $tableSortStates}
											<div class="flex justify-end pt-1">
												<button
													type="button"
													class="btn preset-tonal-surface text-sm"
													onclick={() => {
														resetFilters();
														openState = false;
													}}
												>
													<i class="fa-solid fa-rotate-left mr-2"></i>
													{m.resetFilters()}
												</button>
											</div>
										{/if}
									{/snippet}
								</SuperForm>
							{/if}
						</Popover.Content>
					</Popover.Positioner>
				</Popover>
			{/if}
			{#if search}
				<Search {handler} bind:value={searchValue} />
			{/if}
			{#if pagination && rowsPerPage && groupBy.length === 0}
				<RowsPerPage {handler} />
			{/if}
			{#if showColumnSelector}
				<ColumnSelector
					columns={allColumns}
					visible={visibleColumns}
					onChange={setVisibleColumns}
					onReset={resetColumns}
				/>
			{/if}
			{#if groupableFields.length > 0}
				<GroupBySelector
					fields={groupableFields}
					value={groupBy}
					onChange={(value) => ($tableGroupStates = { ...$tableGroupStates, [stateKey]: value })}
				/>
			{/if}
			<div class="flex space-x-2 items-center compact:flex-wrap compact:gap-y-2">
				{@render optButton?.()}
				{#if canSelectObject}
					{@render selectButton?.()}
				{/if}
				{#if showCreate}
					{@render addButton?.()}
				{/if}
			</div>
		{/if}
	</header>
	{@render quickFilters?.(filterValues, _form, () => {})}
	{#if hiddenRowCount > 0}
		<div
			class="mx-2 mb-2 rounded border border-yellow-200 bg-yellow-50 px-3 py-2 text-xs text-yellow-800"
		>
			{m.objectsNotVisible({ count: hiddenRowCount })}
		</div>
	{/if}
	<!-- Table -->
	<!-- Only the table scrolls sideways, so the pager footer below can stick to the page. -->
	<!-- Own box for the sticky footer: it can rise over rows, never over the header and add button. -->
	<div>
		<div class="overflow-x-auto">
			<!-- Once its columns are resized by hand, each has its width and the table their sum. -->
			<table
				class="table caption-bottom {classesTable} compact:block {columnWidths
					? 'table-fixed [&_td]:overflow-hidden [&_td]:break-words'
					: ''}"
				class:table-interactive={interactive}
				style:width={columnWidths ? `${tableWidth(columnWidths, widthColumns)}px` : undefined}
				style:min-width={columnWidths ? '100%' : undefined}
			>
				{#if columnWidths}
					<colgroup>
						{#each widthColumns as key (key)}
							<col style:width={columnStyleWidth(columnWidths, widthColumns, key)} />
						{/each}
					</colgroup>
				{/if}
				<thead class="table-head {regionHead} compact:block">
					<tr
						class="compact:flex compact:flex-nowrap compact:items-center compact:overflow-x-auto mobile-scroll-fade"
					>
						{#if hasBatchActions && groupBy.length > 0}
							<th class="{regionHeadCell} w-10 compact:hidden"></th>
						{:else if hasBatchActions}
							<th
								class="{regionHeadCell} group/check w-10 text-center cursor-pointer compact:shrink-0 compact:min-h-11 compact:min-w-11"
								data-column={SELECT_COLUMN}
								title={m.selectAll()}
								onclick={(e) => {
									e.stopPropagation();
									toggleSelectAll();
								}}
							>
								<span
									class="inline-flex items-center justify-center w-9 h-9 rounded-full transition-colors group-hover/check:bg-black/10 dark:group-hover/check:bg-surface-100-900/10"
								>
									<input
										type="checkbox"
										class="checkbox pointer-events-none"
										aria-label={m.selectAll()}
										checked={selectAllChecked}
										tabindex={-1}
									/>
								</span>
							</th>
						{/if}
						{#each renderColumnKeys as key (key)}
							<Th
								{handler}
								orderBy={isUnsortableColumn(key) ? undefined : key}
								class="{regionHeadCell} compact:shrink-0 compact:whitespace-nowrap compact:[&>button]:min-h-11 compact:[&>button]:px-2"
								column={key}
							>
								{safeTranslate(tableSource.head[key])}
								{#snippet resizer()}
									{#if !$isBelowMd}
										<ColumnResizer
											column={key}
											label={safeTranslate(tableSource.head[key])}
											state={columnWidths}
											onChange={onColumnWidths}
										/>
									{/if}
								{/snippet}
							</Th>
						{/each}
						{#if displayActions}
							<th
								class="{regionHeadCell} select-none text-end compact:hidden"
								data-column={ACTIONS_COLUMN}
							></th>
						{/if}
					</tr>
					{#if thFilter}
						<tr class="compact:flex compact:flex-wrap compact:gap-2 compact:p-2">
							{#if hasBatchActions}
								<th class="compact:hidden"></th>
							{/if}
							{#each renderColumnKeys as key (key)}
								{#if thFilterFields.includes(key)}
									<ThFilter {handler} filterBy={key} bind:value={headerFilters[key]} />
								{:else}
									<th class="compact:hidden"></th>
								{/if}
							{/each}
						</tr>
					{/if}
				</thead>
				<ContextMenu.Root>
					<ContextMenu.Trigger>
						{#snippet child({ props })}
							<tbody
								{...props}
								class="w-full border-b border-b-surface-100-900 {regionBody} compact:block"
							>
								{#snippet dataRow(row: TableSource['body'][number], rowIndex?: number)}
									{@const meta = row?.meta ?? row}
									{@const cardKey = meta?.id ?? rowIndex}
									{@const cardExpanded = expandedCards.has(cardKey)}
									{@const card = cardLayout(row)}
									<tr
										onclick={(e) => onRowClick(e, row)}
										oncontextmenu={() => (contextMenuOpenRow = row)}
										class="hover:bg-surface-200-800 {groupBy.length
											? 'border-t border-surface-200-800'
											: 'even:bg-surface-100-900'} cursor-pointer compact:relative compact:flex compact:flex-wrap compact:items-baseline compact:gap-x-2 compact:px-3 compact:py-2 compact:border-b compact:border-surface-200-800 {hasBatchActions
											? 'compact:pl-12'
											: ''} {rowEmphasisClass(row)}"
									>
										{#if hasBatchActions}
											{@const selectable = isRowSelectable(row)}
											<td
												class="group/check w-10 text-center compact:absolute compact:left-0 compact:top-0 compact:flex compact:min-h-11 compact:min-w-11 compact:items-center compact:justify-center compact:p-0 {selectable
													? 'cursor-pointer'
													: 'cursor-not-allowed'}"
												onclick={(e) => {
													e.stopPropagation();
													if (selectable) toggleRowSelection(meta.id);
												}}
											>
												<span
													class="inline-flex items-center justify-center w-9 h-9 rounded-full transition-colors {selectable
														? 'group-hover/check:bg-black/10 dark:group-hover/check:bg-surface-100-900/10'
														: ''}"
												>
													<input
														type="checkbox"
														class="checkbox pointer-events-none"
														aria-label={m.selectRow()}
														checked={selectedIds.has(meta?.id)}
														disabled={!selectable}
														tabindex={-1}
													/>
												</span>
											</td>
										{/if}
										{#each renderColumnKeys as key (key)}
											{@const value = row[key]}
											{@const component = fieldComponentMap[key]}
											<td
												data-label={key === card.title || key === card.ref
													? undefined
													: safeTranslate(tableSource.head[key])}
												class="compact:flex compact:flex-col compact:items-start compact:gap-0 compact:border-0 compact:px-0 compact:py-1 compact:data-[label]:before:shrink-0 compact:data-[label]:before:text-xs compact:data-[label]:before:text-surface-600-400 compact:data-[label]:before:content-[attr(data-label)] {key ===
												card.title
													? 'compact:-order-2 compact:font-semibold'
													: key === card.ref
														? 'compact:-order-1 compact:text-surface-600-400'
														: 'compact:w-full'} {!card.shown.includes(key) && !cardExpanded
													? 'compact:hidden'
													: ''}"
											>
												<div class="{regionCell} compact:w-full compact:min-w-0">
													{#if component && browser}
														{@const CellComponent = component}
														{#if CellComponent === LecChartPreview}
															{#key `${meta?.id || rowIndex}-${key}`}
																<CellComponent {meta} cell={value} />
															{/key}
														{:else}
															<CellComponent {meta} cell={value} />
														{/if}
													{:else}
														<div
															data-testid="model-table-td-array-elem"
															class="font-typo-base whitespace-pre-line break-words"
														>
															<!-- last_assessment_status: null means "never assessed", rendered by its own branch. -->
															{#if key !== 'last_assessment_status' && isEmptyCell(value)}
																<span class="text-surface-400-600">--</span>
															{:else if Array.isArray(value)}
																{@const hiddenCount = isRelatedField(key) ? countMasked(value) : 0}
																{@const visibleValues = isRelatedField(key)
																	? value.filter((item) => !isMaskedPlaceholder(item))
																	: value}
																{#if visibleValues.length > 0}
																	<ul class="list-disc pl-4 whitespace-normal">
																		{#each [...visibleValues].sort((a, b) => {
																			if ((!a.str && typeof a === 'object') || (!b.str && typeof b === 'object')) return 0;
																			return safeTranslate(a.str || a).localeCompare(safeTranslate(b.str || b));
																		}) as val}
																			<li>
																				{#if key === 'linked_models' && typeof val === 'string'}
																					{safeTranslate(convertLinkedModelName(val))}
																				{:else if key === 'security_objectives' || key === 'security_capabilities'}
																					{@const [securityObjectiveName, securityObjectiveValue] =
																						Object.entries(val)[0]}
																					{safeTranslate(securityObjectiveName).toUpperCase()}: {securityObjectiveValue}
																				{:else if val.str && val.id}
																					{@const itemHref = getRelatedFieldHref(key, val.id, {
																						fallbackToDashedField: true
																					})}
																					{#if key === 'applied_controls' && val.status && val.status !== '--'}
																						<span
																							class="badge text-xs {APPLIED_CONTROL_STATUS_PRESETS[
																								val.status
																							] ?? NEUTRAL_STATUS_PRESET}"
																							>{safeTranslate(val.status)}</span
																						>
																					{/if}
																					{#if itemHref}
																						<Anchor href={itemHref} class="anchor" stopPropagation
																							>{refPrefix(key, val)}{safeTranslate(val.str)}</Anchor
																						>
																					{:else}
																						{refPrefix(key, val)}{safeTranslate(val.str)}
																					{/if}
																				{:else if val.str}
																					{safeTranslate(val.str)}
																				{:else if typeof val === 'string' && !key.startsWith('cf__') && val.includes(':') && unsafeTranslate(val.split(':')[0])}
																					{@const [labelKey, ...valueParts] = val.split(':')}
																					<span class="text"
																						>{unsafeTranslate(labelKey + 'Colon') ??
																							`${unsafeTranslate(labelKey)}:`}
																						{valueParts.join(':')}</span
																					>
																				{:else}
																					{val ?? '-'}
																				{/if}
																			</li>
																		{/each}
																	</ul>
																	{#if hiddenCount > 0}
																		<p class="mt-1 text-xs text-yellow-700">
																			{m.objectsNotVisible({ count: hiddenCount })}
																		</p>
																	{/if}
																{:else if hiddenCount > 0}
																	<p class="text-xs text-yellow-700">
																		{m.objectsNotVisible({ count: hiddenCount })}
																	</p>
																{:else}
																	--
																{/if}
															{:else if isMaskedPlaceholder(value)}
																{#if isRelatedField(key)}
																	<p class="text-xs text-yellow-700">
																		{m.objectsNotVisible({ count: 1 })}
																	</p>
																{:else}
																	--
																{/if}
															{:else if value && value.str}
																{@const itemHref = value.id
																	? getRelatedFieldHref(key, value.id)
																	: undefined}
																{#if itemHref}
																	{#if key === 'ro_to_couple'}
																		<Anchor
																			breadcrumbAction="push"
																			href={itemHref}
																			class="anchor"
																			stopPropagation
																			>{safeTranslate(toCamelCase(value.str.split(' - ')[0]))} - {value.str.split(
																				'-'
																			)[1]}</Anchor
																		>
																	{:else}
																		<!-- Clamp a wrapper, not the link: a block-level link would fill the
																     cell and steal clicks meant for the row. -->
																		<span class="line-clamp-2" title={safeTranslate(value.str)}
																			><Anchor
																				breadcrumbAction="push"
																				href={itemHref}
																				class="anchor"
																				stopPropagation>{safeTranslate(value.str)}</Anchor
																			></span
																		>
																	{/if}
																{:else}
																	{safeTranslate(value.str) ?? '-'}
																{/if}
															{:else if value && value.hexcolor}
																<HexColorPill
																	hexcolor={value.hexcolor}
																	label={safeTranslate(value.name ?? value.str) ?? '-'}
																	class="ml-2"
																/>
															{:else if ISO_8601_REGEX.test(value) && DATE_FIELDS_TO_FORMAT.includes(key)}
																{formatDateOrDateTime(value, getLocale())}
															{:else if [true, false].includes(value)}
																{@const bd = booleanDisplay(value, key, URLModel)}
																<span class="ml-4"
																	><i
																		class="{bd.icon} {isBooleanIneffective(key, URLModel, row.meta)
																			? 'text-gray-400 opacity-40'
																			: bd.colorClass}"
																	></i></span
																>
															{:else if (value === 'YES' || value === 'NO') && !key.startsWith('cf__')}
																{@const bd = booleanDisplay(value === 'YES', key, URLModel)}
																<span class="ml-4"><i class="{bd.icon} {bd.colorClass}"></i></span>
															{:else if key === 'status' && URLModel === 'vulnerabilities' && VULNERABILITY_STATUS_COLORS[value]}
																<span
																	class="badge text-xs border {VULNERABILITY_STATUS_COLORS[value]
																		.outline}">{safeTranslate(value)}</span
																>
															{:else if key === 'status' && typeof value === 'string' && !(URLModel == 'document-containers' && row.meta?.pending_revision)}
																<span
																	class="badge text-xs {STATUS_PRESETS[
																		row.meta?.status_code ?? value
																	] ?? NEUTRAL_STATUS_PRESET}">{safeTranslate(value)}</span
																>
															{:else if LEVEL_PRESETS[key]?.[value]}
																<span class="badge text-xs {LEVEL_PRESETS[key][value]}"
																	>{safeTranslate(value)}</span
																>
															{:else if key === 'priority' && PRIORITY_FLAGS[String(value).replace('P', '')]}
																<span class="whitespace-nowrap"
																	><i
																		class="fa-solid fa-flag mr-1 {PRIORITY_FLAGS[
																			String(value).replace('P', '')
																		]}"
																	></i>{safeTranslate(value)}</span
																>
															{:else if key === 'progress' || key === 'treatment_progress' || key === 'progress_field' || key === 'completion' || key === 'review_progress'}
																<div class="flex items-center gap-2 min-w-24">
																	<div
																		class="h-1.5 flex-1 rounded-full bg-surface-200-800 overflow-hidden"
																	>
																		<div
																			class="h-full rounded-full bg-primary-500"
																			style="width: {Math.min(100, Math.max(0, Number(value)))}%"
																		></div>
																	</div>
																	<span class="text-xs tabular-nums whitespace-nowrap w-10 text-end"
																		>{safeTranslate('percentageDisplay', { number: value })}</span
																	>
																</div>
															{:else if key === 'last_assessment_status'}
																<!-- The status is nullable: only a missing round is "never assessed". -->
																{#if !meta?.last_assessment_date}
																	<span class="text-surface-500">{m.neverAssessed()}</span>
																{:else}
																	{safeTranslate(value ?? '-')}
																{/if}
															{:else if key === 'translations'}
																{#if Object.keys(value).length > 0}
																	<div class="flex flex-col gap-2">
																		{#each Object.entries(value) as [lang, translation]}
																			<div class="flex flex-row gap-2">
																				<strong>{lang}:</strong>

																				<span>
																					{safeTranslate(
																						typeof translation === 'object' && translation !== null
																							? ((translation as Record<string, string>).name ?? '')
																							: translation
																					)}
																				</span>
																			</div>
																		{/each}
																	</div>
																{:else}
																	--
																{/if}
															{:else if URLModel == 'document-containers' && key === 'status' && row.meta?.pending_revision}
																<div class="flex items-center space-x-2">
																	<span>{safeTranslate(value)}</span>
																	<span
																		class="badge preset-tonal-primary text-xs whitespace-nowrap"
																		data-testid="pending-revision-badge"
																	>
																		v{row.meta.pending_revision.version_number} · {safeTranslate(
																			row.meta.pending_revision.status
																		)}
																	</span>
																</div>
															{:else if URLModel == 'risk-acceptances' && key === 'name' && row.meta?.state}
																<div class="flex items-center space-x-2">
																	<span>{safeTranslate(value ?? '-')}</span>
																	<span
																		class="badge text-xs"
																		class:preset-tonal-success={row.meta.state === 'Accepted'}
																		class:preset-tonal-error={row.meta.state === 'Rejected' ||
																			row.meta.state === 'Revoked'}
																		class:preset-tonal-primary={row.meta.state === 'Submitted'}
																		class:preset-tonal-secondary={row.meta.state === 'Created'}
																	>
																		{row.meta.state === 'Created'
																			? m.draft()
																			: safeTranslate(row.meta.state)}
																	</span>
																</div>
															{:else if (key === 'name' || key === 'str') && row.meta?.is_locked}
																<div class="flex items-center space-x-2">
																	<i class="fa-solid fa-lock text-yellow-600" title={m.isLocked()}
																	></i>
																	<span class="text-yellow-600">{safeTranslate(value ?? '-')}</span>
																</div>
															{:else if key === 'icon_fa_class'}
																<i class="text-lg fa {value}"></i>
															{:else if value && value.name}
																{value.name}
															{:else}
																<!-- NOTE: We will have to handle the ellipses for RTL languages-->
																{@const displayValue =
																	['name', 'description', 'observation', 'ref_id', 'key'].includes(
																		key
																	) ||
																	(key.startsWith('cf__') && typeof value === 'string')
																		? (value ?? '-')
																		: safeTranslate(value ?? '-')}

																{#if displayValue?.length > 300}
																	{displayValue.slice(0, 300)}...
																{:else}
																	{displayValue}
																{/if}
															{/if}
															{@render badge?.(key, row)}
														</div>
													{/if}
												</div>
											</td>
										{/each}
										{#if $isBelowMd && renderColumnKeys.length > card.shown.length}
											<td class="block w-full border-0 px-0 py-0 print:hidden">
												<button
													type="button"
													class="unstyled inline-flex min-h-11 items-center gap-2 text-sm text-primary-600-400"
													aria-expanded={cardExpanded}
													data-testid="card-fields-toggle"
													onclick={(e) => {
														e.stopPropagation();
														toggleCard(cardKey);
													}}
												>
													<i class="fa-solid {cardExpanded ? 'fa-chevron-up' : 'fa-chevron-down'}"
													></i>
													{cardExpanded
														? m.fewerFields()
														: m.moreFields({ count: renderColumnKeys.length - card.shown.length })}
												</button>
											</td>
										{/if}
										{#if displayActions}
											<td
												class="text-end {regionCell} compact:flex compact:w-full compact:items-center compact:justify-end compact:max-h-none compact:max-w-none compact:overflow-visible! compact:border-0 compact:px-0 compact:py-1"
											>
												{#if actions}{@render actions({
														meta: row.meta
													})}{:else if row.meta[identifierField]}
													{@const actionsComponent = fieldComponentMap[CUSTOM_ACTIONS_COMPONENT]}
													<TableRowActions
														deleteForm={disableDelete ? null : deleteForm}
														{model}
														URLModel={actionsURLModel}
														detailURL={`/${actionsURLModel}/${row.meta[identifierField]}${detailQueryParameter}`}
														editURL={!(row.meta.builtin || row.meta.urn) ||
														BUILTIN_EDITABLE_URL_MODELS.includes(URLModel)
															? `/${actionsURLModel}/${row.meta[identifierField]}/edit?next=${encodeURIComponent(page.url.pathname + page.url.search)}`
															: undefined}
														{row}
														hasBody={actionsBody}
														{identifierField}
														{disableEdit}
														{disableView}
														preventDelete={preventDelete(row)}
														preventEdit={preventEdit(row)}
													>
														{#snippet head()}
															{#if actionsHead}
																{@render actionsHead?.()}
															{/if}
														{/snippet}
														{#snippet body()}
															{#if actionsBody}
																{@render actionsBody?.()}
															{/if}
														{/snippet}
														{#snippet tail()}
															{@const ActionsComponent = actionsComponent}

															{#if tail_render}
																{@render tail_render()}
															{:else if ActionsComponent}
																<ActionsComponent
																	meta={row.meta ?? {}}
																	{actionsURLModel}
																	{handler}
																/>
															{/if}
														{/snippet}
													</TableRowActions>
												{/if}
												{#if hasContextMenu && row.meta[identifierField]}
													<button
														type="button"
														class="unstyled md:hidden print:hidden inline-flex min-h-11 min-w-11 items-center justify-center text-xl text-surface-700-300 hover:text-primary-500"
														aria-label={m.actions()}
														aria-haspopup="menu"
														data-testid="tablerow-menu-button"
														onclick={(e) => openRowMenu(e, row)}
													>
														<i class="fa-solid fa-ellipsis-vertical"></i>
													</button>
												{/if}
											</td>
										{/if}
									</tr>
								{/snippet}
								{#if groupBy.length > 0 && hasLoadedOnce}
									{#key groupBy.join()}
										<GroupedRows
											{groupBy}
											query={groupQuery}
											version={groupVersion}
											colspan={renderColumnKeys.length +
												(hasBatchActions ? 1 : 0) +
												(displayActions ? 1 : 0)}
											{loadGroups}
											loadRows={loadGroupRows}
											onCollapse={clearSelection}
											{dataRow}
										/>
									{/key}
								{:else if groupBy.length === 0}
									{#each $rows as row, rowIndex}
										{@render dataRow(row, rowIndex)}
									{/each}
								{/if}
								{#if (loading || isFetching) && $rows.length === 0}
									{#each Array(5) as _}
										<tr class="even:bg-surface-100-900 compact:block" data-testid="row-skeleton">
											{#if hasBatchActions}
												<td class="w-10 compact:hidden"></td>
											{/if}
											{#each renderColumnKeys as key, colIdx (key)}
												<td
													class="compact:block compact:px-3 {colIdx >= 2 ? 'compact:hidden' : ''}"
												>
													<div class={regionCell}>
														<div class="space-y-2 py-2 animate-pulse">
															<div class="h-4 rounded bg-surface-200-800"></div>
															<div class="h-4 w-3/5 rounded bg-surface-200-800"></div>
														</div>
													</div>
												</td>
											{/each}
											{#if displayActions}
												<td class="text-end {regionCell} compact:hidden"></td>
											{/if}
										</tr>
									{/each}
								{/if}
							</tbody>
						{/snippet}
					</ContextMenu.Trigger>
					{#if contextMenuDisplayEdit || contextMenuDisplayView || contextMenuDisplayDelete || Object.hasOwn(contextMenuActions, URLModel)}
						<ContextMenu.Content
							class="z-50 min-w-[180px] outline-hidden bg-surface-50-950 px-1 py-1.5 shadow-md border border-surface-200-800 rounded-md"
						>
							{#if Object.hasOwn(contextMenuActions, URLModel)}
								{#each contextMenuActions[URLModel] as action}
									<action.component row={contextMenuOpenRow} {handler} {URLModel} {action} />
								{/each}
								<ContextMenu.Separator class="-mx-1 my-1 block h-px bg-surface-100-900" />
							{/if}
							{#if contextMenuDisplayEdit}
								<ContextMenu.Item
									class="flex h-10 w-full select-none items-center rounded-xs py-3 pl-3 pr-1.5 text-sm font-medium cursor-pointer data-highlighted:bg-surface-100-900"
									onclick={() => {
										goto(
											`/${actionsURLModel}/${contextMenuOpenRow?.meta[identifierField]}/edit?next=${encodeURIComponent(page.url.pathname + page.url.search)}`,
											{
												breadcrumbAction: 'push'
											}
										);
									}}
								>
									{m.edit()}
								</ContextMenu.Item>
							{/if}
							{#if contextMenuDisplayView}
								<ContextMenu.Item
									class="flex h-10 w-full select-none items-center rounded-xs py-3 pl-3 pr-1.5 text-sm font-medium cursor-pointer data-highlighted:bg-surface-100-900"
									onclick={() => {
										goto(
											`/${actionsURLModel}/${contextMenuOpenRow?.meta[identifierField]}${detailQueryParameter}`,
											{
												breadcrumbAction: 'push'
											}
										);
									}}
								>
									{m.view()}
								</ContextMenu.Item>
							{/if}
							{#if contextMenuDisplayDelete}
								<ContextMenu.Separator class="-mx-1 my-1 block h-px bg-surface-100-900" />
								<ContextMenu.Item
									class="flex h-10 w-full select-none items-center rounded-xs py-3 pl-3 pr-1.5 text-sm font-medium cursor-pointer text-red-500 data-highlighted:bg-surface-100-900"
									onclick={() => {
										if (URLModel === 'folders') {
											contextMenuPromptModalConfirmDelete(
												contextMenuOpenRow?.meta[identifierField],
												contextMenuOpenRow
											);
										} else {
											contextMenuModalConfirmDelete(
												contextMenuOpenRow?.meta[identifierField],
												contextMenuOpenRow
											);
										}
									}}
								>
									{m.delete()}
								</ContextMenu.Item>
							{/if}
						</ContextMenu.Content>
					{/if}
				</ContextMenu.Root>
				{#if tableSource.foot}
					<tfoot class="table-foot {regionFoot}">
						<tr>
							{#each tableSource.foot as cell}
								<td class={regionFootCell}>{cell}</td>
							{/each}
						</tr>
					</tfoot>
				{/if}
			</table>
		</div>
		<!-- Outside the table: an empty tbody stays empty (tests count rows) and no context menu targets it. -->
		{#if !loading && !isFetching && inFlight === 0 && $rows.length === 0}
			<div
				data-testid="table-empty"
				class="flex flex-col items-center gap-4 px-4 py-8 text-center text-sm text-surface-600-400"
			>
				<p>
					{loadFailed ? m.errorLoadingData() : isNarrowed ? m.noResults() : m.noEntriesFound()}
				</p>
				<!-- After a failure too: a saved filter on a deleted object is one cause. -->
				{#if isNarrowed}
					<button
						type="button"
						class="btn preset-outlined-primary-500"
						data-testid="table-empty-clear"
						onclick={clearFilters}
					>
						<i class="fa-solid fa-filter-circle-xmark" aria-hidden="true"></i>
						{m.clearFilters()}
					</button>
				{:else if !loadFailed && showCreate && onEmptyAdd}
					<button
						type="button"
						class="btn preset-filled-primary-500"
						data-testid="table-empty-add"
						onclick={() => onEmptyAdd()}
					>
						<i class="fa-solid fa-plus" aria-hidden="true"></i>
						{safeTranslate(`add-${model?.localName}`)}
					</button>
				{/if}
			</div>
		{/if}

		<footer
			class="flex flex-wrap justify-between items-center gap-x-8 gap-y-2 p-2 sticky compact:static bottom-0 z-10 bg-surface-50-950 border-t border-surface-200-800"
		>
			{#if groupBy.length > 0}
				<span class="text-sm" data-testid="row-count">{$tableRowCount?.total ?? 0} {m.items()}</span
				>
			{:else if rowCount && pagination}
				<RowCount {handler} />
			{/if}
			{#if pagination && groupBy.length === 0}
				<Pagination {handler} {URLModel} scrollTarget={tableWrapEl} syncToUrl={syncFiltersToUrl} />
			{/if}
		</footer>
	</div>
</div>
