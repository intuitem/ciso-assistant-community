<script lang="ts">
	import { safeTranslate, translateChoiceLabel } from '#lib/utils/i18n.js';
	import { fetchAllByIds, fetchAllPages } from '#lib/utils/pagination.js';
	import { findHiddenIds } from '#lib/utils/related-visibility.js';
	import type { CacheLock } from '#lib/utils/types.js';
	import { onMount, untrack, type Component } from 'svelte';
	import { formFieldProxy, type SuperForm } from 'sveltekit-superforms';
	import { getSearchTarget, normalizeSearchString } from '#lib/utils/helpers.js';
	import MultiSelect, { type LoadOptionsParams } from 'svelte-multiselect';
	import { getContext, onDestroy } from 'svelte';
	import * as m from '#paraglide/messages.js';
	import { run } from 'svelte/legacy';

	interface Option {
		label: string;
		value: string | number;
		suggested?: boolean;
		translatedLabel?: string;
		path?: string[];
		infoString?: {
			string: string;
			position: 'suffix' | 'prefix';
			classes?: string;
		};
		contentType?: string;
		searchLabels?: string[];
	}

	type FieldContext = 'form-input' | 'filter-input';

	interface Props {
		fieldContext?: FieldContext;
		label?: string | undefined;
		baseClass?: string;
		field: string;
		valuePath?: string; // Default will be handled in destructuring
		helpText?: string | undefined;
		/** Extra classes on the help text, for a field whose hint carries an action. */
		helpTextClass?: string;
		form: SuperForm<Record<string, unknown>, any>;
		resetForm?: boolean;
		multiple?: boolean;
		nullable?: boolean;
		mandatory?: boolean;
		disabled?: boolean;
		hidden?: boolean;
		translateOptions?: boolean;
		enableDoubleDash?: boolean;
		options?: Option[];
		optionsEndpoint?: string;
		optionsDetailedUrlParameters?: [string, string][];
		/** Resolve selected values ignoring `optionsDetailedUrlParameters`, so a link
		 * outside the dependent filter isn't dropped on save. */
		hydrateSelectionUnfiltered?: boolean;
		optionsLabelField?: string;
		optionsValueField?: string;
		browserCache?: RequestCache;
		optionsExtraFields?: [string, string][];
		additionalMultiselectOptions?: Record<string, any>;
		optionsInfoFields?: {
			fields: {
				field: string; // Field name in the object
				path?: string; // Optional, used for nested fields};
				translate?: boolean; // Optional, used for translating the field
				display?: (value: any) => string;
			}[];
			position?: 'suffix' | 'prefix'; // Default: 'suffix'
			separator?: string; // Default: ' '
			classes?: string; // Optional, used for custom styling
		};
		pathField?: string;
		optionsSuggestions?: any[];
		optionsSelf?: any;
		optionsSelfSelect?: boolean;
		allowUserOptions?: boolean | 'append';
		onChange?: (value: any) => void;
		cacheLock?: CacheLock;
		cachedValue?: any[] | undefined;
		cachedOptions?: any[] | undefined;
		includeAllOptionFields?: boolean;
		mount?: (value: any) => void;
		optionSnippet?: import('svelte').Snippet<[Record<string, any>]>;
		placeholder?: string;
		lazy?: boolean;
		lazyLimit?: number;
		lazyThreshold?: number;
		maxVisibleChips?: number;
		portalDropdown?: boolean;
		/**
		 * POC. An icon inside the field opens a large dialog with the model's
		 * list-view filters and columns. It shows on every form field over an
		 * endpoint of objects, whatever the length of the list; false hides it.
		 */
		advancedLookup?: boolean;
	}

	let {
		fieldContext = 'form-input',
		label = undefined,
		baseClass = '',
		field,
		valuePath = field,
		helpText = undefined,
		helpTextClass = '',
		form,
		resetForm = false,
		multiple = false,
		nullable = false,
		mandatory = false,
		disabled = false,
		hidden = false,
		translateOptions = true,
		enableDoubleDash = false,
		options = [],
		optionsEndpoint = '',
		optionsDetailedUrlParameters = [],
		hydrateSelectionUnfiltered = false,
		optionsLabelField = 'name',
		optionsValueField = 'id',
		browserCache = 'default',
		optionsExtraFields = [],
		optionsInfoFields = {
			fields: [],
			position: 'suffix',
			separator: ' ',
			classes: 'text-surface-600-400'
		},
		additionalMultiselectOptions = {},
		pathField = '',
		optionsSuggestions = [],
		optionsSelf = null,
		optionsSelfSelect = false,
		allowUserOptions = false,
		onChange = () => {},
		includeAllOptionFields = false,
		cacheLock = {
			promise: new Promise((res) => res(null)),
			resolve: (x: any) => x
		},
		cachedValue = $bindable(),
		cachedOptions = $bindable(),
		mount = () => null,
		optionSnippet = undefined,
		placeholder = '',
		// Opt-in: /autocomplete omits optionsInfoFields/optionsExtraFields sources,
		// so those badges vanish. Flip once viewsets declare autocomplete_fields.
		lazy = false,
		lazyLimit = 50,
		lazyThreshold = 100,
		maxVisibleChips: _maxVisibleChips = 3,
		portalDropdown = false,
		advancedLookup = undefined
	}: Props = $props();

	// Clamp to supported CSS range (chip-max-1 through chip-max-5 in app.css)
	const maxVisibleChips = Math.max(1, Math.min(5, _maxVisibleChips));

	const inputId = `form-input-${field.replaceAll('_', '-')}`;

	// svelte-multiselect ≥11.8 puts our `id` on its role="combobox" <input>, so a
	// visible <label for={inputId}> names it natively. Two patches remain (the lib
	// exposes no props for them): re-role the chips <ul> — it directly contains the
	// <input>, which axe's "list" rule (WCAG 1.3.1) flags inside a plain list — and,
	// with no visible <label> (e.g. column filters), name the input directly.
	let outerDiv: HTMLElement | null = $state(null);
	$effect(() => {
		if (!outerDiv) return;
		outerDiv.querySelector('ul.selected')?.setAttribute('role', 'group');
		if (label === undefined) {
			const a11yName = placeholder?.trim() || field.replaceAll('_', ' ');
			outerDiv.querySelector('input[role="combobox"]')?.setAttribute('aria-label', a11yName);
		} else {
			// A visible <label for> names the input; drop any stale fallback so it wins.
			outerDiv.querySelector('input[role="combobox"]')?.removeAttribute('aria-label');
		}
	});

	if (translateOptions) {
		options = options.map((option) => ({
			...option,
			translatedLabel: translateChoiceLabel(option.label, option.value)
		}));
	}

	let optionHashmap: Record<string, Option> = {};
	let _disabled = $state(disabled);

	const { value, errors, constraints } = formFieldProxy(form, valuePath);

	const initialValue = resetForm ? undefined : $value;
	// Set by the form or page that edits an existing object; elsewhere hidden ids are dropped.
	const formKeepsHiddenLinks = getContext<boolean | undefined>('formKeepsHiddenLinks') ?? false;

	type SelectValue = string | number | undefined;

	let selected: Option[] = $state([]);
	// svelte-multiselect creates user options as `{ label }` without a value key
	let selectedValues: SelectValue[] = $derived(
		selected.map((item: any) =>
			item != null && typeof item === 'object' ? (item.value ?? item.label) : item
		)
	);
	// Ids of the initial value the user cannot see: no option carries them, so they
	// stay in the value apart from `selected` until the user removes them.
	let hiddenIds: string[] = $state([]);
	// Ids whose hydration GET failed: kept in the value until a remount re-resolves them.
	let unresolvedSelectionIds: string[] = $state([]);
	let isInternalUpdate = false;
	let optionsLoaded = $state(Boolean(options.length));
	const default_value = nullable ? null : '';

	// Seed `selected` synchronously when static options are passed and a form value
	// already exists. Without this, the reactive `run()` below fires its first pass
	// with selected=[] and overwrites $value to [] before onMount restores it — a
	// race that wipes selections on remount (e.g. when a parent `{#key options}`
	// block tears the component down on options change).
	if (
		initialValue !== undefined &&
		initialValue !== null &&
		initialValue !== '' &&
		options.length > 0
	) {
		const ids = (Array.isArray(initialValue) ? initialValue : [initialValue]).map(String);
		selected = options.filter((item) => ids.includes(String(item.value)));
	}

	const multiSelectOptions = {
		minSelect: multiple && $constraints && $constraints.required === true ? 1 : 0,
		maxSelect: multiple ? undefined : 1,
		liSelectedClass: multiple
			? '!chip !bg-surface-300-700 !text-surface-900-100'
			: '!bg-transparent',
		inputClass: 'focus:ring-0! focus:outline-hidden!',
		closeDropdownOnSelect: !multiple,
		...(portalDropdown ? { portal: { active: true }, ulOptionsClass: 'portaled-options' } : {}),
		...additionalMultiselectOptions
	};

	let isLoading = $state(false);
	// Static-options selects have nothing to search server-side.
	let effectiveLazy = $state(lazy && Boolean(optionsEndpoint));
	const LAZY_COUNT_VALUE = '__lazy_count__';
	// The library derives the next offset from its own list length, which the
	// pinned suggestions and the count row inflate — track the server offset here.
	let lazyServerOffset = 0;
	let lazyGeneration = 0;
	let lazyShown = new Set<string>();
	let multiSelectOpen = $state(false);
	const updateMissingConstraint = getContext<Function>('updateMissingConstraint');

	function autocompleteBase() {
		// optionsEndpoint may carry a query string ("folders?content_type=DO"):
		// the /autocomplete action must be inserted before it. Some callers
		// already target the autocomplete action — don't double the segment.
		const [path, query] = optionsEndpoint.split('?');
		const base = path.endsWith('/autocomplete') ? path : `${path}/autocomplete`;
		return query ? `${base}?${query}` : base;
	}

	// Surface suggested options in lazy mode, where no option list is fetched
	// up front — otherwise suggestions would only appear after typing.
	function seedSuggestions() {
		if (!optionsSuggestions?.length) return;
		const existing = new Set(options.map((o) => o.value));
		const suggested = processOptions(optionsSuggestions).filter((o) => !existing.has(o.value));
		if (suggested.length > 0) {
			options = [...options, ...suggested];
		}
	}

	function buildEndpoint(
		extra?: Record<string, string>,
		baseOverride?: string,
		includeDetailedParams = true
	) {
		let endpoint = `/${baseOverride ?? optionsEndpoint}`;
		const urlParams = new URLSearchParams();

		if (includeDetailedParams && Array.isArray(optionsDetailedUrlParameters)) {
			for (const [param, value] of optionsDetailedUrlParameters) {
				// URLSearchParams already encodes; pre-encoding would double-encode.
				if (param && value) {
					urlParams.append(param, value);
				}
			}
		}

		if (extra) {
			for (const [k, v] of Object.entries(extra)) {
				urlParams.set(k, v);
			}
		}

		const queryString = urlParams.toString();
		if (queryString) {
			endpoint += endpoint.includes('?') ? '&' : '?';
			endpoint += queryString;
		}
		return endpoint;
	}

	async function fetchOptions() {
		isLoading = true;
		try {
			if (optionsEndpoint) {
				if (lazy) {
					// Probe with a capped fetch to decide lazy vs eager
					const probeEndpoint = buildEndpoint({
						limit: String(lazyThreshold + 1)
					});
					const probeResponse = await fetch(probeEndpoint, { cache: browserCache });
					if (probeResponse.ok) {
						const probeData = await probeResponse.json();
						const items = probeData?.results ?? probeData;
						const returnedCount = Array.isArray(items) ? items.length : 0;
						// Only a paginated envelope can have been truncated; a bare array
						// is already complete and has no /autocomplete to search against.
						const paginated =
							Boolean(probeData) && !Array.isArray(probeData) && 'count' in probeData;
						const totalCount = paginated ? probeData.count : returnedCount;
						if (!paginated || (totalCount <= lazyThreshold && returnedCount >= totalCount)) {
							effectiveLazy = false;
							if (returnedCount > 0) {
								options = processOptions(items);
							}
							const isRequired = mandatory || $constraints?.required;
							const hasNoOptions = options.length === 0;
							const isMissing = isRequired && hasNoOptions;
							if (updateMissingConstraint) {
								updateMissingConstraint(field, isMissing);
							}
						} else {
							// Large dataset — stay in lazy mode, only fetch selected items
							effectiveLazy = true;
							await fetchSelectedItems();
							seedSuggestions();
						}
					} else {
						// Probe failed — fall back to lazy mode
						effectiveLazy = true;
						await fetchSelectedItems();
						seedSuggestions();
					}
				} else {
					// Explicit eager mode: fetch the complete collection, not
					// just the first server page.
					const data = await fetchAllPages(cachedFetch, buildEndpoint());
					if (data.length > 0) {
						options = processOptions(data);
					}
					const isRequired = mandatory || $constraints?.required;
					const hasNoOptions = options.length === 0;
					const isMissing = isRequired && hasNoOptions;
					if (updateMissingConstraint) {
						updateMissingConstraint(field, isMissing);
					}
				}
				// The browsable list can omit a current value the user may still see
				// (a deactivated owner): resolve it by id so it shows by name, like
				// lazy mode does, instead of being dropped or counted as hidden
				// below. Only id-valued fields can be resolved this way.
				if (!effectiveLazy && !resetForm && optionsValueField === 'id' && !allowUserOptions) {
					try {
						await fetchSelectedItems();
					} catch (error) {
						console.warn(`Could not resolve the selection from ${optionsEndpoint}:`, error);
					}
					// An empty list was flagged above as missing options: the
					// resolved value means the field has one after all.
					if (updateMissingConstraint && options.length > 0) {
						updateMissingConstraint(field, false);
					}
				}
				// Before optionsLoaded: the value sync must see them from its first run.
				hiddenIds = await detectHiddenIds();
				optionsLoaded = true;
			}
			// Only seed the selection when the user hasn't picked anything yet:
			// on edit forms this tail runs after async round-trips (probe +
			// hydration in lazy mode), and a fast user can change the value
			// before it lands — seeding then would clobber their choice back
			// to the initial value, which is what would get saved.
			if (
				selected.length === 0 &&
				initialValue !== undefined &&
				initialValue !== null &&
				initialValue !== ''
			) {
				const ids = (Array.isArray(initialValue) ? initialValue : [initialValue]).map(String);
				selected = options.filter((item) => ids.includes(String(item.value)));
			} else if (selected.length === 0 && options.length === 1 && $constraints?.required) {
				selected = [options[0]];
			}
		} catch (error) {
			console.error(`Error fetching ${optionsEndpoint}:`, error);
		} finally {
			isLoading = false;
		}
	}

	async function detectHiddenIds(): Promise<string[]> {
		if (!formKeepsHiddenLinks || fieldContext !== 'form-input' || optionsValueField !== 'id')
			return [];
		if (initialValue === undefined || initialValue === null || initialValue === '') return [];
		const known = new Set(options.map((o) => String(o.value)));
		const missing = (Array.isArray(initialValue) ? initialValue : [initialValue])
			.map(String)
			.filter((id) => !known.has(id));
		return findHiddenIds(cachedFetch, optionsEndpoint, missing);
	}

	// fetch with the component's cache mode, for the paging helpers.
	const cachedFetch: typeof fetch = (input, init) => fetch(input, { cache: browserCache, ...init });

	const NULL_OPTION: Option = { label: '--', value: '--', translatedLabel: '--' };

	$effect(() => {
		if (enableDoubleDash && !optionsEndpoint) {
			const isNullOptionMissing = options.every((option) => option.value !== '--');

			if (isNullOptionMissing) {
				options = [NULL_OPTION, ...options];
			}
		}
	});

	// Resolve `ids` into `options` by fetching them by id. `unfiltered` ignores the
	// dependent filters (optionsDetailedUrlParameters), so a link outside the browse
	// list still resolves. Chunked and paged by fetchAllByIds; a lookup by id also
	// asks for deactivated actors, which browsing hides.
	async function hydrateIds(
		ids: string[],
		{ unfiltered = false, keepOptions = false } = {}
	): Promise<void> {
		if (ids.length === 0) return;
		// These narrow who can be picked, not who already is: a stored approver who
		// lost the role, or is the current user, stays until someone removes them.
		const [path, query = ''] = (effectiveLazy ? autocompleteBase() : optionsEndpoint).split('?');
		const lookupParams = query
			.split('&')
			.filter((param) => param && !['is_approver=true', 'exclude_current=true'].includes(param));
		const lookupBase = [path, ...(lookupParams.length ? [lookupParams.join('&')] : [])].join('?');
		const isActors = optionsEndpoint.split('?')[0].replace(/\/autocomplete$/, '') === 'actors';
		const data = await fetchAllByIds(
			cachedFetch,
			buildEndpoint(isActors ? { include_inactive: 'true' } : undefined, lookupBase, !unfiltered),
			ids
		);
		if (data.length > 0) {
			const hydrated = processOptions(data);
			const hydratedValues = new Set(hydrated.map((o) => String(o.value)));
			// Keep what is already known: the selection in lazy mode, the full list
			// in eager mode. keepOptions forces the full list even in lazy mode, so a
			// one-shot restore does not drop an already-loaded page.
			const kept = effectiveLazy && !keepOptions ? selected : options;
			options = [...kept.filter((o) => !hydratedValues.has(String(o.value))), ...hydrated];
		}
	}

	async function fetchSelectedItems() {
		// Hydrate the current form value, not the mount-time one: a re-fetch
		// (e.g. after a dependent form update) must not resurrect the initial
		// selection and drop what the user just picked.
		const current = $value ?? initialValue;
		if (current === undefined || current === null || current === '') return;
		// Eager mode already holds the browsable options: only resolve the rest.
		const known = new Set(effectiveLazy ? [] : options.map((o) => String(o.value)));
		const ids = (Array.isArray(current) ? current : [current])
			.map(String)
			.filter((id) => !known.has(id));
		if (ids.length === 0) return;
		try {
			// Opt-in: resolve ignoring the browse filters, so a link outside them
			// isn't dropped on save.
			await hydrateIds(ids, { unfiltered: hydrateSelectionUnfiltered });
		} catch (error) {
			// Keep these ids on failure so the save doesn't silently unlink them.
			unresolvedSelectionIds = [...new Set([...unresolvedSelectionIds, ...ids])];
			throw error;
		}
		unresolvedSelectionIds = unresolvedSelectionIds.filter((id) => !ids.includes(id));
	}

	// svelte-multiselect `loadOptions` callback: an empty search browses the
	// collection page by page, a non-empty one narrows it server-side.
	async function loadLazyPage({ search, offset, limit }: LoadOptionsParams) {
		if (offset === 0) {
			lazyGeneration++;
			lazyServerOffset = 0;
			lazyShown = new Set();
		}
		const generation = lazyGeneration;
		const term = search.trim();
		const params: Record<string, string> = {
			limit: String(limit),
			offset: String(lazyServerOffset),
			// Order by what the label shows; DRF drops fields a model lacks.
			ordering:
				optionsLabelField === 'auto' ? 'ref_id,name' : optionsLabelField.replaceAll('.', '__')
		};
		if (term) params.search = term;
		const endpoint = buildEndpoint(params, autocompleteBase());
		try {
			const response = await fetch(endpoint, { cache: 'no-store' });
			if (!response.ok) {
				console.error(`Error loading ${optionsEndpoint}: ${response.status} ${endpoint}`);
				return { options: [], hasMore: false };
			}
			const data = await response.json();
			if (generation !== lazyGeneration) return { options: [], hasMore: false };
			const items: unknown[] = data?.results ?? data ?? [];
			const total: number | undefined = data?.count;
			lazyServerOffset += items.length;
			const hasMore = total !== undefined && lazyServerOffset < total;

			const pinned =
				offset === 0 && !term && optionsSuggestions?.length
					? processOptions(optionsSuggestions)
					: [];
			const page = [...pinned, ...processOptions(items, false)].filter((o) => {
				const key = String(o.value);
				if (lazyShown.has(key)) return false;
				lazyShown.add(key);
				return true;
			});

			const known = new Set(options.map((o) => String(o.value)));
			const unknown = page.filter((o) => !known.has(String(o.value)));
			if (unknown.length > 0) options = [...options, ...unknown];

			if (offset === 0 && hasMore) {
				page.unshift({
					label: m.lazyResultsCount({ count: total }),
					value: LAZY_COUNT_VALUE,
					disabled: true
				} as Option);
			}
			return { options: page, hasMore };
		} catch (error) {
			console.error(`Error loading ${optionsEndpoint}:`, error);
			return { options: [], hasMore: false };
		}
	}

	const lazyLoadOptions = {
		fetch: loadLazyPage,
		batchSize: lazyLimit,
		debounceMs: 300
	};

	function processOptions(objects: any[], sort = true) {
		const append = (x: string, y: string) => (!y ? x : !x || x == '' ? y : x + ' - ' + y);

		const processed = objects
			.map((object) => {
				const composedLabel =
					optionsLabelField === 'auto'
						? append(object.ref_id, object.name || object.description)
						: getNestedValue(object, optionsLabelField);
				// Lightweight payloads (e.g. autocomplete) may lack the label
				// fields — fall back to the server-side display string.
				const mainLabel = composedLabel || object.str || '';

				const extraParts = optionsExtraFields.map((fieldPath) => {
					const value = getNestedValue(object, fieldPath[0], fieldPath[1]);
					return value !== undefined ? value.toString() : '';
				});

				const path: string[] =
					pathField && object?.[pathField]
						? object[pathField].map((obj: { str: string; id: string }) => {
								return obj.str;
							})
						: [];

				const infoFields = optionsInfoFields.fields
					.map((f) => {
						const value = getNestedValue(object, f.field, f.path);
						return f.display ? f.display(value) : f.translate ? safeTranslate(value) : value;
					})
					.filter(Boolean);

				let infoString: { string: string; position: 'suffix' | 'prefix' } | undefined = undefined;
				if (infoFields.length > 0) {
					const separator = optionsInfoFields.separator || ' ';
					const position = optionsInfoFields.position || 'suffix';
					infoString = {
						string: infoFields.join(separator),
						position: position,
						...optionsInfoFields
					};
				}

				const fullLabel = `${extraParts.length ? extraParts.join('/') + '/' : ''}${mainLabel}`;
				const valueField = getNestedValue(object, optionsValueField);

				const opt = {
					label: fullLabel,
					value: valueField,
					suggested: optionsSuggestions?.some(
						(s) => getNestedValue(s, optionsValueField) === valueField
					),
					translatedLabel: translateChoiceLabel(fullLabel, valueField),
					path,
					infoString,
					contentType: object?.content_type || '',
					searchLabels: object?.filtering_labels?.map((l: { str: string }) => l.str)
				};

				if (includeAllOptionFields) {
					return { ...opt, ...object };
				} else {
					return opt;
				}
			})
			.filter(
				(option) =>
					optionsSelfSelect || option.value !== getNestedValue(optionsSelf, optionsValueField)
			);
		// Server-paged batches keep the server order: sorting each page on its own
		// would interleave out of order once pages are appended.
		if (sort)
			processed.sort((a, b) => {
				// Show suggested items first
				if (a.suggested && !b.suggested) return -1;
				if (!a.suggested && b.suggested) return 1;
				// Sort folder by path
				if (a.contentType && b.contentType) {
					const aPath = a.path.join('') + a.label;
					const bPath = b.path.join('') + b.label;
					const alphaCompare = aPath.localeCompare(bPath);
					return alphaCompare !== 0 ? alphaCompare : aPath.length - bPath.length;
				}

				return a.translatedLabel!.toLowerCase().localeCompare(b.translatedLabel!.toLowerCase());
			});

		// Prepend a "--" (unset) option, unless one is already present
		const unsetLabels = new Set(['--', 'undefined']); // taken from Select.svelte
		if (
			enableDoubleDash &&
			!processed.find((o) => unsetLabels.has(o.label?.toLowerCase()) || o.value == null)
		) {
			return [{ label: '--', value: '--', translatedLabel: '--' }, ...processed];
		}
		return processed;
	}

	function getNestedValue(obj: any, path: string, field = '') {
		if (field) return obj[path]?.[field];
		return path.split('.').reduce((o, p) => (o || {})[p], obj);
	}

	let isDestroyed = false;

	onMount(async () => {
		await fetchOptions();
		mount($value);
		const cacheResult = await cacheLock.promise;
		// Restore once per session, never from a torn-down instance.
		if (cacheResult && cacheResult.length > 0 && !cacheLock.applied && !isDestroyed) {
			// Resolve cached ids the dependent filter leaves out, or the draft loses
			// them on save (id-based endpoints only).
			const present = new Set(options.map((o) => String(o.value)));
			const canHydrate = Boolean(optionsEndpoint) && optionsValueField === 'id';
			const missing = canHydrate ? cacheResult.map(String).filter((id) => !present.has(id)) : [];
			const beforeHydrate = selected;
			if (missing.length > 0) {
				try {
					await hydrateIds(missing, { unfiltered: true, keepOptions: true });
				} catch {
					unresolvedSelectionIds = [...new Set([...unresolvedSelectionIds, ...missing])];
				}
			}
			if (!cacheLock.applied && !isDestroyed) {
				cacheLock.applied = true;
				// A value the user picked during the async hydration wins over the draft.
				if (selected === beforeHydrate) {
					const byValue = new Map(options.map((o) => [String(o.value), o]));
					selected = cacheResult
						.map((value: string | number) => byValue.get(String(value)))
						.filter((o): o is Option => Boolean(o));
				}
			}
		}
	});

	$effect(() => {
		if (!isInternalUpdate && optionsLoaded && $value !== initialValue) {
			const valueArray = (
				$value !== undefined && $value !== null && $value !== ''
					? Array.isArray($value)
						? $value
						: [$value]
					: []
			).map(String);
			// An external change (reset, dependent field) decides the hidden and the
			// unresolved ids too.
			const keptHidden = untrack(() => hiddenIds).filter((id) => valueArray.includes(id));
			if (keptHidden.length !== untrack(() => hiddenIds).length) hiddenIds = keptHidden;
			const keptUnresolved = untrack(() => unresolvedSelectionIds).filter((id) =>
				valueArray.includes(id)
			);
			if (keptUnresolved.length !== untrack(() => unresolvedSelectionIds).length)
				unresolvedSelectionIds = keptUnresolved;
			if (valueArray.length === 0) {
				selected = [];
			} else {
				// Resolve from the known options, but never drop an already
				// selected option just because the (lazy, page-sized) option
				// list was replaced meanwhile.
				const known = new Map<string, Option>();
				for (const item of [...untrack(() => selected), ...options]) {
					known.set(String(item.value), item);
				}
				selected = valueArray.map((v) => known.get(v)).filter((o): o is Option => Boolean(o));
			}
		}
	});

	async function handleSelectChange() {
		if (allowUserOptions && selectedValues.length > 0) {
			for (const val of selectedValues) {
				if (!options.some((opt) => opt.value === val)) {
					const newOption: Option = { label: val as string, value: val as string };
					options = [...options, newOption];
				}
			}
		}

		// change($value);
		await onChange($value);
		// dispatch('cache', selected);
	}

	function arraysEqual(
		arr1: string | number | SelectValue[] | null | undefined,
		arr2: string | number | SelectValue[] | null | undefined
	): boolean {
		const normalize = (val: string | number | SelectValue[] | null | undefined) => {
			// Treat '' as "no selection" alongside null/undefined: a non-nullable
			// select uses default_value '', so an empty selection ([]) and an
			// empty-string value are equivalent. Without this, arraysEqual([], '')
			// is false and the value-sync run() keeps re-firing onChange after the
			// field is cleared, which loops the page (e.g. clearing Target Table).
			const arr = Array.isArray(val)
				? val
				: val !== null && val !== undefined && val !== ''
					? [val]
					: [];
			return arr.map((v) => (v === null || v === undefined ? v : String(v)));
		};

		const a1 = normalize(arr1);
		const a2 = normalize(arr2);

		if (a1.length !== a2.length) return false;

		const set1 = new Set(a1);
		const set2 = new Set(a2);

		for (const value of set1) {
			if (!set2.has(value)) return false;
		}

		return true;
	}

	run(() => {
		optionHashmap = options.reduce((acc, option) => {
			acc[option.value] = option;
			return acc;
		}, {});
	});

	run(() => {
		cachedValue = selectedValues.length > 0 ? selectedValues : undefined;
		cachedOptions = selected;
	});

	run(() => {
		// A single-value field links one object: picking one replaces the hidden or
		// unresolved one.
		if (!multiple && selectedValues.length > 0) {
			if (untrack(() => hiddenIds.length > 0)) hiddenIds = [];
			if (untrack(() => unresolvedSelectionIds.length > 0)) unresolvedSelectionIds = [];
		}
	});

	run(() => {
		// Only update value after options are loaded.
		// Read $value with untrack so this run() only fires on selected changes (user actions),
		// not on external form resets — preventing fight-back against programmatic value clears.
		const selectedIds = new Set(selectedValues.map(String));
		// An id resolved into the selection is no longer unresolved: drop it, or
		// removing its chip would let the sync below re-add the link.
		if (unresolvedSelectionIds.some((id) => selectedIds.has(id))) {
			unresolvedSelectionIds = unresolvedSelectionIds.filter((id) => !selectedIds.has(id));
		}
		const nextValues = [
			...selectedValues,
			...hiddenIds,
			...unresolvedSelectionIds.filter((id) => !hiddenIds.includes(id))
		];
		if (
			!isInternalUpdate &&
			optionsLoaded &&
			!arraysEqual(
				nextValues,
				untrack(() => $value)
			)
		) {
			isInternalUpdate = true;
			$value = multiple ? nextValues : (nextValues[0] ?? default_value);
			handleSelectChange();
			isInternalUpdate = false;
		}
	});

	run(() => {
		_disabled =
			disabled ||
			(Boolean(selected.length && options.length === 1 && $constraints?.required) &&
				!effectiveLazy);
	});

	onDestroy(() => {
		isDestroyed = true;
		if (updateMissingConstraint) {
			updateMissingConstraint(field, false);
		}
	});

	// Advanced lookup (POC): wherever the options are objects of a model, whatever
	// the length of the list, so that a given field always offers it. Not before
	// the options are loaded: until then the field does not write its value.
	const lookupEnabled = $derived(
		advancedLookup !== false &&
			fieldContext === 'form-input' &&
			Boolean(optionsEndpoint) &&
			optionsValueField === 'id' &&
			!allowUserOptions &&
			optionsLoaded
	);
	// Loaded on first use: it pulls in the list-view definitions, which import this component.
	let LookupDialog: Component<any> | null = $state(null);
	let lookupOpen = $state(false);

	async function openLookup() {
		LookupDialog ??= (await import('./AdvancedLookup.svelte')).default;
		lookupOpen = true;
	}

	// undefined for the object the form edits, which processOptions leaves out.
	function lookupOption(row: Record<string, any>): Option | undefined {
		const id = getNestedValue(row, optionsValueField);
		return processOptions([row], false).find((o) => o.value === id);
	}

	function applyLookup(picked: Option[]) {
		const current = new Map(selected.map((o) => [String(o.value), o]));
		const known = new Map(options.map((o) => [String(o.value), o]));
		const fresh = picked.filter(
			(o) => !current.has(String(o.value)) && !known.has(String(o.value))
		);
		// The field takes the picks before the lookup closes: it is never shown,
		// or reopened, on the value it had before.
		if (fresh.length > 0) options = [...options, ...fresh];
		selected = picked.map((o) => {
			const id = String(o.value);
			return current.get(id) ?? known.get(id) ?? o;
		});
		lookupOpen = false;
		if (effectiveLazy && fresh.length > 0) alignLookupPicks(fresh);
	}

	// The dropdown pages come from /autocomplete: rebuild the new picks from it
	// too, so a pick reads like the dropdown's own entry for it. Only the option
	// objects are swapped: what was selected or removed meanwhile stands. If the
	// request fails the picks stay as the lookup built them.
	async function alignLookupPicks(fresh: Option[]) {
		try {
			const data = await fetchAllByIds(
				cachedFetch,
				buildEndpoint(undefined, autocompleteBase()),
				fresh.map((o) => String(o.value))
			);
			const aligned = new Map(processOptions(data, false).map((o) => [String(o.value), o]));
			const align = (o: Option) => aligned.get(String(o.value)) ?? o;
			options = options.map(align);
			selected = selected.map(align);
		} catch (error) {
			console.warn(`Could not resolve the lookup selection from ${optionsEndpoint}:`, error);
		}
	}

	// What makes two options one and the same for the library, which hides the
	// selected ones from the dropdown and refuses to add one twice. On a field
	// over objects that is their id: the lookup and the dropdown build an option
	// from different payloads, and it is still one object. Elsewhere, its content.
	function optionKey(option: unknown): string {
		if (optionsEndpoint && optionsValueField === 'id' && option !== null) {
			const id = typeof option === 'object' ? (option as Option).value : undefined;
			if (typeof id === 'string' || typeof id === 'number') return String(id);
		}
		return JSON.stringify(option);
	}

	const searchTargetMap = $derived(new Map(options.map((opt) => [opt, getSearchTarget(opt)])));

	// Chip overflow: hide chips beyond max when dropdown is closed (multi-select only)
	const overflowCount = $derived(
		multiple && maxVisibleChips > 0 && !multiSelectOpen
			? Math.max(0, selected.length - maxVisibleChips)
			: 0
	);

	// Svelte action: restyle a chip's <li> as a "+N" badge (hide × button, muted background)
	function styleAsBadge(node: HTMLElement) {
		const li = node.closest('li');
		if (!li) return;
		li.style.cssText =
			'background: var(--color-surface-300-700) !important; cursor: pointer !important; color: var(--color-surface-700-300) !important;';
		const removeBtn = li.querySelector('button');
		if (removeBtn) (removeBtn as HTMLElement).style.display = 'none';
		return {
			destroy() {
				li.style.cssText = '';
				if (removeBtn) (removeBtn as HTMLElement).style.display = '';
			}
		};
	}

	// CSS class added to outerDiv — matching rules in app.css hide overflow chips via :nth-child
	const overflowCssClass = $derived(overflowCount > 0 ? `chip-max-${maxVisibleChips}` : '');

	const fastFilter = (opt: Option, searchText: string) => {
		if (!searchText) {
			return true;
		}

		const target = searchTargetMap.get(opt) || '';

		const normalizedSearch = normalizeSearchString(searchText);
		const searchTerms = normalizedSearch.split(' ').filter(Boolean);

		if (searchTerms.length === 0) {
			return true;
		}

		return searchTerms.every((term) => target.includes(term));
	};
</script>

<div class={baseClass} hidden={hidden || undefined}>
	{#if label !== undefined}
		{#if $constraints?.required || mandatory}
			<label class="text-sm font-semibold" for={inputId}
				>{label} <span class="text-red-500">*</span></label
			>
		{:else}
			<label class="text-sm font-semibold" for={inputId}>{label}</label>
		{/if}
	{/if}
	{#if $errors && $errors._errors}
		<div>
			{#each $errors._errors as error}
				<p class="text-error-500 text-xs font-medium">{safeTranslate(error)}</p>
			{/each}
		</div>
	{:else if $errors && $errors.length > 0}
		<div>
			{#each $errors as error}
				<p class="text-error-500 text-xs font-medium">{safeTranslate(error)}</p>
			{/each}
		</div>
	{/if}
	<div
		class="control overflow-x-clip flex items-center space-x-2"
		data-testid="{fieldContext}-{field.replaceAll('_', '-')}"
	>
		{#if Array.isArray($value)}
			{#each $value as val}
				<input type="hidden" name={field} value={val} />
			{/each}
			{#if $value.length === 0}
				<!-- Empty arrays render no inputs, so in `dataType: 'form'` mode the field
				     vanishes from the submission (superForm skips absent keys) and the backend
				     never clears the relation. Emit a marker the write action turns back into
				     an explicit empty array. -->
				<input type="hidden" name="__empty_arrays" value={field} />
			{/if}
		{:else if $value}
			<input type="hidden" name={field} value={$value} />
		{/if}

		<MultiSelect
			bind:selected
			bind:open={multiSelectOpen}
			bind:outerDiv
			id={inputId}
			options={new Proxy(options, {
				get(target, prop, receiver) {
					// Fix: svelte-multiselect's add() uses Array.includes() (reference equality) to
					// check if a clicked option already exists. In Svelte 5, reactive proxy wrapping
					// breaks reference identity, causing it to overwrite the clicked option with the
					// raw search text. Override includes() to compare by .value instead.
					if (prop === 'includes') {
						return (item: unknown) =>
							item !== null && typeof item === 'object' && 'value' in (item as object)
								? (target as Option[]).some((opt) => opt.value === (item as Option).value)
								: false;
					}
					return Reflect.get(target, prop, receiver);
				}
			})}
			{...multiSelectOptions}
			outerDivClass="!input !bg-surface-100-900 !flex {lookupEnabled
				? '!pl-2 !pr-9'
				: '!px-2'} {overflowCssClass}"
			disabled={_disabled}
			allowEmpty={true}
			{allowUserOptions}
			duplicates={false}
			key={optionKey}
			filterFunc={fastFilter}
			loadOptions={effectiveLazy ? lazyLoadOptions : undefined}
			noMatchingOptionsMsg={effectiveLazy ? m.noResultFound() : undefined}
			placeholder={placeholder || (effectiveLazy ? m.typeToSearch() : '')}
		>
			{#snippet afterInput()}
				{#if lookupEnabled}
					<!-- Pinned to the field's right edge, where its padding leaves room.
					     A mouseup reaching the field would open the dropdown. -->
					<button
						type="button"
						class="absolute right-2 top-1/2 size-6 -translate-y-1/2 rounded text-surface-500 transition-colors hover:bg-surface-200-800 hover:text-surface-700-300 enabled:cursor-pointer"
						data-testid="{fieldContext}-{field.replaceAll('_', '-')}-advanced-lookup"
						aria-label={m.advancedLookup()}
						title={m.advancedLookup()}
						disabled={_disabled}
						onmouseup={(event) => event.stopPropagation()}
						onclick={openLookup}
					>
						<i class="fa-solid fa-table-list text-sm" aria-hidden="true"></i>
					</button>
				{/if}
			{/snippet}
			{#snippet option({ option })}
				{#if option.value === LAZY_COUNT_VALUE}
					<span class="text-sm italic text-surface-600-400">{option.label}</span>
				{:else if optionSnippet}
					{@render optionSnippet?.(option)}
				{:else}
					{#if option.infoString?.position === 'prefix'}
						<span class="text-xs {option.infoString.classes}">
							{option.infoString.string}
						</span>
					{/if}
					{#if option.path}
						<span>
							{#each option.path as item}
								<span class="text-surface-600-400 font-light">
									{item} /&nbsp;
								</span>
							{/each}
						</span>
					{/if}
					{#if translateOptions && option}
						{#if field === 'ro_to_couple'}
							{@const [firstPart, ...restParts] = option.label.split(' - ')}
							{safeTranslate(firstPart)} - {restParts.join(' - ')}
						{:else}
							{option.translatedLabel}
						{/if}
					{:else}
						{option.label || option}
					{/if}
					{#if option.infoString?.position === 'suffix'}
						<span class="text-xs {option.infoString.classes}">
							{option.infoString.string}
						</span>
					{/if}
					{#if option.suggested}
						<span class="text-sm text-surface-600-400"> {m.suggestedParentheses()}</span>
					{/if}
				{/if}
			{/snippet}
			{#snippet selectedItem({ option })}
				{@const chipIdx = selected.findIndex((s) => s.value === option.value)}
				{#if overflowCount > 0 && chipIdx === maxVisibleChips}
					<span use:styleAsBadge>+{overflowCount}</span>
				{:else}
					{@const coupleParts =
						translateOptions && field === 'ro_to_couple' && typeof option.label === 'string'
							? option.label.split(' - ')
							: null}
					{@const displayLabel = coupleParts
						? `${safeTranslate(coupleParts[0])} - ${coupleParts.slice(1).join(' - ')}`
						: translateOptions
							? (option.translatedLabel ?? option.label ?? option)
							: (option.label ?? option)}
					{#if option.infoString?.position === 'prefix'}
						<span class="text-xs text-surface-600-400">{option.infoString.string}&nbsp;</span>
					{/if}
					{#if option.path}
						<span>
							{#each option.path as item, idx}
								<span class="text-xs font-light">
									{item}
									{#if idx < option.path.length - 1}
										&nbsp;/
									{/if}&nbsp;
								</span>
							{/each}
						</span>
					{/if}
					<span class="inline-block max-w-[30ch] truncate align-bottom" title={displayLabel}>
						{displayLabel}
					</span>
					{#if option.infoString?.position === 'suffix'}
						<span class="text-xs text-surface-600-400">&nbsp;{option.infoString.string}</span>
					{/if}
					{#if option.suggested}
						<span class="text-sm text-surface-600-400"> {m.suggestedParentheses()}</span>
					{/if}
				{/if}
			{/snippet}
		</MultiSelect>
		<!-- Hidden + unresolved links: kept in the value with no normal chip. Gated on
		optionsLoaded so an in-flight load can't be cleared before it settles. -->
		{#if optionsLoaded && (hiddenIds.length > 0 || unresolvedSelectionIds.length > 0)}
			{@const invisibleLinkCount = new Set([...hiddenIds, ...unresolvedSelectionIds]).size}
			<span
				class="chip shrink-0 gap-1 bg-surface-200-800 text-surface-700-300 text-xs italic"
				data-testid="{fieldContext}-{field.replaceAll('_', '-')}-hidden-links"
			>
				<i class="fa-solid fa-eye-slash" aria-hidden="true"></i>
				{m.hiddenLinksCount({ count: invisibleLinkCount })}
				{#if !_disabled}
					<button
						type="button"
						aria-label={m.removeHiddenLinks()}
						title={m.removeHiddenLinks()}
						onclick={() => {
							hiddenIds = [];
							unresolvedSelectionIds = [];
						}}
					>
						<i class="fa-solid fa-xmark" aria-hidden="true"></i>
					</button>
				{/if}
			</span>
		{/if}
		{#if isLoading}
			<svg
				class="animate-spin h-5 w-5 text-primary-500 loading-spinner"
				xmlns="http://www.w3.org/2000/svg"
				fill="none"
				viewBox="0 0 24 24"
				data-testid="loading-spinner"
			>
				<circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"
				></circle>
				<path
					class="opacity-75"
					fill="currentColor"
					d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"
				>
				</path>
			</svg>
		{/if}
	</div>
	{#if helpText}
		<p class="text-sm text-surface-600-400 whitespace-pre-line {helpTextClass}">{helpText}</p>
	{/if}
	{#if lookupOpen && LookupDialog}
		<LookupDialog
			title={label ?? safeTranslate(field)}
			endpoint={buildEndpoint()}
			{selected}
			{multiple}
			clearable={!($constraints?.required || mandatory)}
			toOption={lookupOption}
			onApply={applyLookup}
			onClose={() => (lookupOpen = false)}
		/>
	{/if}
</div>
