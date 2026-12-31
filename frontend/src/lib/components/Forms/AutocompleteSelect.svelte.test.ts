import { fireEvent, render, waitFor } from '@testing-library/svelte';
import type { ComponentProps } from 'svelte';
import { get, type Writable } from 'svelte/store';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import AutocompleteSelect from './AutocompleteSelect.svelte';
import type { CacheLock } from '#lib/utils/types.js';

// svelte-multiselect reads prefers-reduced-motion at import; jsdom has no matchMedia.
vi.hoisted(() => {
	window.matchMedia ??= ((query: string) => ({
		matches: false,
		media: query,
		onchange: null,
		addEventListener: () => {},
		removeEventListener: () => {},
		addListener: () => {},
		removeListener: () => {},
		dispatchEvent: () => false
	})) as typeof window.matchMedia;
});

// The generated translations are tens of MB: loading them here for a few
// labels makes the coverage run exhaust the heap. Every message echoes its key.
vi.mock('#paraglide/messages.js', () => {
	const messages: object = new Proxy(
		{},
		{
			has: (_, key) => typeof key === 'string' && key !== 'then',
			get: (_, key) => {
				if (typeof key !== 'string' || key === 'then') return undefined;
				if (key === 'm') return messages;
				return (params?: Record<string, unknown>) =>
					params ? `${key} ${Object.values(params).join(' ')}` : key;
			}
		}
	);
	return messages;
});

const field = vi.hoisted(() => ({
	initial: undefined as unknown,
	value: undefined as unknown as Writable<unknown>
}));

vi.mock('sveltekit-superforms', async (importOriginal) => {
	const { writable } = await import('svelte/store');
	return {
		// The advanced lookup builds a real form of its own for its filters.
		...(await importOriginal<typeof import('sveltekit-superforms')>()),
		formFieldProxy: () => {
			field.value = writable(field.initial);
			return { value: field.value, errors: writable(undefined), constraints: writable({}) };
		}
	};
});

// formFieldProxy is mocked, so the form instance itself is never read.
const form = {} as ComponentProps<typeof AutocompleteSelect>['form'];

const ALICE = { id: 'a1', str: 'alice.active@example.com' };
// Deactivated: the actors endpoint only returns it with include_inactive=true.
const BOB = { id: 'b2', str: 'bob.departed@example.com' };

function stubActorsEndpoint(active = [ALICE]) {
	const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
		const url = new URL(String(input), 'http://localhost');
		const rows = url.searchParams.get('include_inactive') === 'true' ? [...active, BOB] : active;
		const ids = url.searchParams.get('id')?.split(',');
		const results = ids ? rows.filter((r) => ids.includes(r.id)) : rows;
		return {
			ok: true,
			json: async () => ({ count: results.length, next: null, previous: null, results })
		} as Response;
	});
	vi.stubGlobal('fetch', fetchMock);
	return fetchMock;
}

afterEach(() => {
	vi.unstubAllGlobals();
});

describe('AutocompleteSelect selected-value hydration', () => {
	it('keeps a current value the browsable list omits', async () => {
		const fetchMock = stubActorsEndpoint();
		field.initial = [ALICE.id, BOB.id];

		const { container } = render(AutocompleteSelect, {
			form,
			field: 'owner',
			multiple: true,
			optionsEndpoint: 'actors',
			optionsLabelField: 'str'
		});

		await waitFor(() => expect(container.textContent).toContain(BOB.str));
		expect(get(field.value)).toEqual([ALICE.id, BOB.id]);
		// Only the missing id is resolved, through the include_inactive switch.
		const hydration = fetchMock.mock.calls
			.map(([u]) => new URL(String(u), 'http://localhost'))
			.filter((u) => u.searchParams.has('id'));
		expect(hydration).toHaveLength(1);
		expect(hydration[0].searchParams.get('id')).toBe(BOB.id);
		expect(hydration[0].searchParams.get('include_inactive')).toBe('true');
	});

	it('keeps a selected id in the value when its hydration request fails', async () => {
		// The filtered hydration fails; the unfiltered browse and visibility lookup
		// succeed, so BOB is visible (not a hidden link) yet never resolved.
		const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
			const url = new URL(String(input), 'http://localhost');
			const byId = url.searchParams.has('id');
			const filtered = url.searchParams.has('processing');
			if (byId && filtered) throw new Error('hydration failed');
			const rows = byId ? [BOB] : [ALICE];
			return {
				ok: true,
				json: async () => ({ count: rows.length, next: null, previous: null, results: rows })
			} as Response;
		});
		vi.stubGlobal('fetch', fetchMock);
		field.initial = [ALICE.id, BOB.id];

		render(AutocompleteSelect, {
			props: {
				form,
				field: 'owner',
				multiple: true,
				optionsEndpoint: 'people',
				optionsLabelField: 'str',
				optionsDetailedUrlParameters: [['processing', 'X']]
			},
			context: new Map([['formKeepsHiddenLinks', true]])
		});

		// Wait for the visibility lookup (after the failed hydration), then let the
		// value sync settle.
		await waitFor(() =>
			expect(
				fetchMock.mock.calls.some(([u]) => {
					const url = new URL(String(u), 'http://localhost');
					return url.searchParams.has('id') && !url.searchParams.has('processing');
				})
			).toBe(true)
		);
		await new Promise((r) => setTimeout(r, 100));
		expect(get(field.value)).toEqual([ALICE.id, BOB.id]);
	});

	it('surfaces a failed-hydration link in the hidden-links chip and lets it be removed', async () => {
		// BOB's filtered hydration fails (unresolved) but the unfiltered visibility
		// lookup finds it, so it is not a hidden link: it is kept in the value with no
		// normal chip and must surface in the hidden-links chip, removable from there.
		const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
			const url = new URL(String(input), 'http://localhost');
			const byId = url.searchParams.has('id');
			const filtered = url.searchParams.has('processing');
			if (byId && filtered) throw new Error('hydration failed');
			const rows = byId ? [BOB] : [ALICE];
			return {
				ok: true,
				json: async () => ({ count: rows.length, next: null, previous: null, results: rows })
			} as Response;
		});
		vi.stubGlobal('fetch', fetchMock);
		field.initial = [ALICE.id, BOB.id];

		const { container } = render(AutocompleteSelect, {
			props: {
				form,
				field: 'owner',
				multiple: true,
				optionsEndpoint: 'personal-data',
				optionsLabelField: 'str',
				optionsDetailedUrlParameters: [['processing', 'X']]
			},
			context: new Map([['formKeepsHiddenLinks', true]])
		});

		const chip = await waitFor(() => {
			const el = container.querySelector('[data-testid="form-input-owner-hidden-links"]');
			expect(el).not.toBeNull();
			return el as Element;
		});
		await waitFor(() => expect(get(field.value)).toEqual([ALICE.id, BOB.id]));

		await fireEvent.click(chip.querySelector('button') as HTMLButtonElement);
		await waitFor(() => expect(get(field.value)).toEqual([ALICE.id]));
	});

	it('removing the hidden links also drops an id whose hydration failed', async () => {
		// A full outage fails every by-id GET, so BOB lands in both the hidden and the
		// unresolved ids. Removing the hidden-links chip must not leave it in the value.
		const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
			const url = new URL(String(input), 'http://localhost');
			if (url.searchParams.has('id')) throw new Error('outage');
			return {
				ok: true,
				json: async () => ({ count: 1, next: null, previous: null, results: [ALICE] })
			} as Response;
		});
		vi.stubGlobal('fetch', fetchMock);
		field.initial = [ALICE.id, BOB.id];

		const { container } = render(AutocompleteSelect, {
			props: {
				form,
				field: 'owner',
				multiple: true,
				optionsEndpoint: 'people',
				optionsLabelField: 'str',
				optionsDetailedUrlParameters: [['processing', 'X']]
			},
			context: new Map([['formKeepsHiddenLinks', true]])
		});

		const chip = await waitFor(() => {
			const el = container.querySelector('[data-testid="form-input-owner-hidden-links"]');
			expect(el).not.toBeNull();
			return el as Element;
		});
		expect(get(field.value)).toEqual([ALICE.id, BOB.id]);

		await fireEvent.click(chip.querySelector('button') as HTMLButtonElement);
		await waitFor(() => expect(get(field.value)).toEqual([ALICE.id]));
	});

	it.each([false, true])(
		'keeps a stored approver who can no longer be picked (lazy: %s)',
		async (lazy) => {
			const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
				const url = new URL(String(input), 'http://localhost');
				const ids = url.searchParams.get('id')?.split(',');
				const narrowed = ['is_approver', 'exclude_current'].some((p) => url.searchParams.has(p));
				const rows = narrowed ? [ALICE] : [ALICE, BOB];
				const results = ids ? rows.filter((r) => ids.includes(r.id)) : rows;
				// Past the lazy threshold, so the lazy picker stays lazy.
				const count = ids ? results.length : 1000;
				return {
					ok: true,
					json: async () => ({ count: lazy ? count : results.length, next: null, results })
				} as Response;
			});
			vi.stubGlobal('fetch', fetchMock);
			field.initial = [ALICE.id, BOB.id];

			const { container } = render(AutocompleteSelect, {
				form,
				field: 'approvers',
				multiple: true,
				lazy,
				optionsEndpoint: 'users?is_approver=true&exclude_current=true',
				optionsLabelField: 'str'
			});

			await waitFor(() => expect(container.textContent).toContain(BOB.str));
			expect(get(field.value)).toEqual([ALICE.id, BOB.id]);
			const lookup = fetchMock.mock.calls
				.map(([u]) => new URL(String(u), 'http://localhost'))
				.find((u) => u.searchParams.has('id'));
			expect(lookup?.searchParams.has('is_approver')).toBe(false);
			expect(lookup?.searchParams.has('exclude_current')).toBe(false);
		}
	);

	it('names a deactivated owner and still counts an invisible one as hidden', async () => {
		stubActorsEndpoint();
		const invisible = 'c3';
		field.initial = [ALICE.id, BOB.id, invisible];

		const { container } = render(AutocompleteSelect, {
			props: {
				form,
				field: 'owner',
				multiple: true,
				optionsEndpoint: 'actors',
				optionsLabelField: 'str'
			},
			context: new Map([['formKeepsHiddenLinks', true]])
		});

		await waitFor(() => expect(container.textContent).toContain(BOB.str));
		const hidden = await waitFor(() => {
			const chip = container.querySelector('[data-testid="form-input-owner-hidden-links"]');
			expect(chip).not.toBeNull();
			return chip as Element;
		});
		expect(hidden.textContent).toContain('1');
		expect(get(field.value)).toEqual([ALICE.id, BOB.id, invisible]);
	});

	it('clears the missing-options flag once the only value is resolved', async () => {
		stubActorsEndpoint([]);
		field.initial = [BOB.id];
		const updateMissingConstraint = vi.fn();

		const { container } = render(AutocompleteSelect, {
			props: {
				form,
				field: 'owner',
				multiple: true,
				mandatory: true,
				optionsEndpoint: 'actors',
				optionsLabelField: 'str'
			},
			context: new Map([['updateMissingConstraint', updateMissingConstraint]])
		});

		await waitFor(() => expect(container.textContent).toContain(BOB.str));
		expect(updateMissingConstraint.mock.calls).toEqual([
			['owner', true],
			['owner', false]
		]);
	});

	it('asks for deactivated rows on the actors endpoint only', async () => {
		const fetchMock = stubActorsEndpoint();
		field.initial = [ALICE.id, 'elsewhere'];

		const { container } = render(AutocompleteSelect, {
			form,
			field: 'assets',
			multiple: true,
			optionsEndpoint: 'assets',
			optionsLabelField: 'str'
		});

		await waitFor(() => expect(container.textContent).toContain(ALICE.str));
		const urls = fetchMock.mock.calls.map(([u]) => new URL(String(u), 'http://localhost'));
		expect(urls.some((u) => u.searchParams.get('id') === 'elsewhere')).toBe(true);
		expect(urls.some((u) => u.searchParams.has('include_inactive'))).toBe(false);
	});

	it('does not resolve by id when every value is already listed', async () => {
		const fetchMock = stubActorsEndpoint();
		field.initial = [ALICE.id];

		const { container } = render(AutocompleteSelect, {
			form,
			field: 'owner',
			multiple: true,
			optionsEndpoint: 'actors',
			optionsLabelField: 'str'
		});

		await waitFor(() => expect(container.textContent).toContain(ALICE.str));
		expect(fetchMock).toHaveBeenCalledTimes(1);
	});

	it('does not resolve by id for fields whose value is not an id', async () => {
		const fetchMock = stubActorsEndpoint();
		field.initial = 'urn:missing';

		render(AutocompleteSelect, {
			form,
			field: 'framework',
			optionsEndpoint: 'actors',
			optionsLabelField: 'str',
			optionsValueField: 'urn'
		});

		await waitFor(() => expect(fetchMock).toHaveBeenCalled());
		await new Promise((r) => setTimeout(r, 50));
		expect(fetchMock).toHaveBeenCalledTimes(1);
	});
});

describe('AutocompleteSelect cache restore', () => {
	it('a torn-down picker does not consume the shared cache restore', async () => {
		stubActorsEndpoint();
		field.initial = [];
		let releaseCache: (value: string[]) => void = () => {};
		const cacheLock: CacheLock = {
			promise: new Promise<string[]>((resolve) => (releaseCache = resolve)),
			resolve: () => {}
		};

		// The first picker parks at `await cacheLock.promise` once its options load.
		const first = render(AutocompleteSelect, {
			form,
			field: 'owner',
			multiple: true,
			optionsEndpoint: 'actors',
			optionsLabelField: 'str',
			cacheLock
		});
		await waitFor(() => expect(first.container.textContent).toContain(ALICE.str));

		// Destroy it, then release the cache: the dead instance must not claim the lock,
		// or a `{#key}` remount's live picker would skip its own restore.
		first.unmount();
		releaseCache([ALICE.id]);
		await new Promise((r) => setTimeout(r, 20));
		expect(cacheLock.applied).toBeFalsy();

		// A fresh picker sharing the same lock still restores.
		field.initial = [];
		render(AutocompleteSelect, {
			form,
			field: 'owner',
			multiple: true,
			optionsEndpoint: 'actors',
			optionsLabelField: 'str',
			cacheLock
		});
		await waitFor(() => expect(cacheLock.applied).toBe(true));
		// Not just the flag: the draft itself must be restored into the value.
		await waitFor(() => expect(get(field.value)).toEqual([ALICE.id]));
	});

	it('restores a cached draft id the dependent filter leaves out', async () => {
		// Create draft: the picker remounts filtered (processing=X) so the browse list
		// holds only ALICE, but the cached draft also holds BOB from outside the filter.
		const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
			const url = new URL(String(input), 'http://localhost');
			const idParam = url.searchParams.get('id');
			const filtered = url.searchParams.has('processing');
			if (idParam) {
				const ids = idParam.split(',');
				const pool = filtered ? [ALICE] : [ALICE, BOB];
				const rows = pool.filter((r) => ids.includes(r.id));
				return {
					ok: true,
					json: async () => ({ count: rows.length, next: null, previous: null, results: rows })
				} as Response;
			}
			return {
				ok: true,
				json: async () => ({ count: 1, next: null, previous: null, results: [ALICE] })
			} as Response;
		});
		vi.stubGlobal('fetch', fetchMock);
		field.initial = [];

		let releaseCache: (value: string[]) => void = () => {};
		const cacheLock: CacheLock = {
			promise: new Promise<string[]>((resolve) => (releaseCache = resolve)),
			resolve: () => {}
		};

		render(AutocompleteSelect, {
			props: {
				form,
				field: 'owner',
				multiple: true,
				optionsEndpoint: 'personal-data',
				optionsLabelField: 'str',
				optionsDetailedUrlParameters: [['processing', 'X']],
				cacheLock
			}
		});

		await waitFor(() => expect(fetchMock).toHaveBeenCalled());
		releaseCache([ALICE.id, BOB.id]);

		// Both the in-filter (ALICE) and the out-of-filter (BOB) cached ids survive.
		await waitFor(() => expect(get(field.value)).toEqual([ALICE.id, BOB.id]));
	});

	it('does not overwrite a value the user set while the restore is resolving', async () => {
		// The out-of-filter id (BOB) hydration is held pending; meanwhile the form
		// value changes. The late restore must not re-add the stale cached BOB.
		let releaseBob: (value: unknown) => void = () => {};
		const bobPending = new Promise((resolve) => (releaseBob = resolve));
		const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
			const url = new URL(String(input), 'http://localhost');
			const idParam = url.searchParams.get('id');
			if (idParam?.includes(BOB.id)) await bobPending;
			if (idParam) {
				const rows = [ALICE, BOB].filter((r) => idParam.split(',').includes(r.id));
				return {
					ok: true,
					json: async () => ({ count: rows.length, next: null, previous: null, results: rows })
				} as Response;
			}
			return {
				ok: true,
				json: async () => ({ count: 1, next: null, previous: null, results: [ALICE] })
			} as Response;
		});
		vi.stubGlobal('fetch', fetchMock);
		field.initial = [];

		let releaseCache: (value: string[]) => void = () => {};
		const cacheLock: CacheLock = {
			promise: new Promise<string[]>((resolve) => (releaseCache = resolve)),
			resolve: () => {}
		};

		render(AutocompleteSelect, {
			props: {
				form,
				field: 'owner',
				multiple: true,
				optionsEndpoint: 'personal-data',
				optionsLabelField: 'str',
				optionsDetailedUrlParameters: [['processing', 'X']],
				cacheLock
			}
		});

		await waitFor(() => expect(fetchMock).toHaveBeenCalled());
		releaseCache([ALICE.id, BOB.id]);
		// Wait for the held BOB hydration to be in flight, then the user settles on ALICE.
		await waitFor(() =>
			expect(fetchMock.mock.calls.some(([u]) => String(u).includes(BOB.id))).toBe(true)
		);
		field.value.set([ALICE.id]);
		releaseBob({});

		// BOB is not resurrected: the user's choice wins over the stale draft.
		await new Promise((r) => setTimeout(r, 50));
		expect(get(field.value)).toEqual([ALICE.id]);
	});

	it('does not hydrate missing cached ids for a non-id field', async () => {
		// A static / non-id field cannot resolve a value by id, so the restore must
		// not fire an id lookup for a cached value it does not list.
		const fetchMock = vi.fn(async () => {
			return {
				ok: true,
				json: async () => ({ count: 1, next: null, previous: null, results: [ALICE] })
			} as Response;
		});
		vi.stubGlobal('fetch', fetchMock);
		field.initial = [];

		let releaseCache: (value: string[]) => void = () => {};
		const cacheLock: CacheLock = {
			promise: new Promise<string[]>((resolve) => (releaseCache = resolve)),
			resolve: () => {}
		};

		render(AutocompleteSelect, {
			props: {
				form,
				field: 'owner',
				multiple: true,
				optionsEndpoint: 'personal-data',
				optionsValueField: 'str',
				optionsLabelField: 'str',
				cacheLock
			}
		});

		await waitFor(() => expect(fetchMock).toHaveBeenCalled());
		releaseCache([ALICE.str, BOB.str]);
		await waitFor(() => expect(cacheLock.applied).toBe(true));
		// No by-id request was ever issued for the missing cached value.
		expect(
			fetchMock.mock.calls.some(([u]) => new URL(String(u), 'http://x').searchParams.has('id'))
		).toBe(false);
	});
});

describe('AutocompleteSelect advanced lookup button', () => {
	const LOOKUP = '[data-testid$="-advanced-lookup"]';
	const people = (count: number) =>
		Array.from({ length: count }, (_, i) => ({ id: `p${i}`, str: `person${i}@example.com` }));

	beforeAll(async () => {
		// jsdom has the <dialog> element but not its modal behaviour.
		HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
			this.setAttribute('open', '');
		};
		HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
			this.removeAttribute('open');
		};
		// Nor the Web Animations API, which a chip leaving the field goes through.
		Element.prototype.getAnimations ??= () => [];
		// The field loads the dialog on first use; that import is slow under test.
		await import('./AdvancedLookup.svelte');
	}, 120_000);

	async function renderWith(
		count: number,
		props: Partial<ComponentProps<typeof AutocompleteSelect>> = {}
	) {
		const fetchMock = stubActorsEndpoint(people(count));
		field.initial = [];
		const { container } = render(AutocompleteSelect, {
			form,
			field: 'owner',
			multiple: true,
			optionsEndpoint: 'assets',
			optionsLabelField: 'str',
			...props
		});
		await waitFor(() => expect(fetchMock).toHaveBeenCalled());
		// Let the options settle: the icon only shows once they are loaded.
		await new Promise((r) => setTimeout(r, 50));
		return container;
	}

	it('shows whatever the length of the list', async () => {
		for (const count of [0, 3, 40]) {
			const container = await renderWith(count);
			expect(container.querySelector(LOOKUP), `${count} options`).not.toBeNull();
		}
	});

	it('shows for a multi-select and a single-select alike', async () => {
		const multi = await renderWith(3);
		expect(multi.querySelector('[data-testid="form-input-owner-advanced-lookup"]')).not.toBeNull();

		const single = await renderWith(3, { multiple: false, field: 'approver' });
		expect(
			single.querySelector('[data-testid="form-input-approver-advanced-lookup"]')
		).not.toBeNull();
	});

	it('can be turned off for a field', async () => {
		const off = await renderWith(40, { advancedLookup: false });

		expect(off.querySelector(LOOKUP)).toBeNull();
	});

	it('is not offered where the value is not an object id', async () => {
		const byUrn = await renderWith(40, { optionsValueField: 'urn' });
		expect(byUrn.querySelector(LOOKUP)).toBeNull();

		const freeText = await renderWith(40, { allowUserOptions: true });
		expect(freeText.querySelector(LOOKUP)).toBeNull();
	});

	it('is not offered on a filter widget', async () => {
		const container = await renderWith(40, { fieldContext: 'filter-input' });

		expect(container.querySelector(LOOKUP)).toBeNull();
	});

	it('opens the lookup on the field value and writes the picks back on apply', async () => {
		const fetchMock = stubActorsEndpoint(people(30));
		field.initial = ['p2'];
		const { container } = render(AutocompleteSelect, {
			form,
			field: 'owner',
			multiple: true,
			// No list definition for this model: the lookup shows the label alone.
			optionsEndpoint: 'people',
			optionsLabelField: 'str'
		});
		const button = await waitFor(() => {
			const found = container.querySelector<HTMLButtonElement>(LOOKUP);
			expect(found).not.toBeNull();
			return found as HTMLButtonElement;
		});

		button.click();
		const row = (label: string) =>
			waitFor(() => {
				const input = document.body.querySelector<HTMLInputElement>(
					`[data-testid="advanced-lookup"] tbody input[aria-label="${label}"]`
				);
				expect(input).not.toBeNull();
				return input as HTMLInputElement;
			});
		expect((await row('person2@example.com')).checked).toBe(true);
		(await row('person7@example.com')).click();
		document.body
			.querySelector<HTMLButtonElement>('[data-testid="advanced-lookup-apply"]')
			?.click();

		await waitFor(() => expect(get(field.value)).toEqual(['p2', 'p7']));
		await waitFor(() =>
			expect(document.body.querySelector('[data-testid="advanced-lookup"]')).toBeNull()
		);
		// The lookup reads the list endpoint itself, page by page.
		const paged = fetchMock.mock.calls
			.map(([u]) => new URL(String(u), 'http://localhost'))
			.filter((u) => u.searchParams.has('offset'));
		expect(paged.length).toBeGreaterThan(0);
	});

	it('takes the picks at once on a lazy field, whatever happens before their late hydration', async () => {
		const rows = people(30);
		let answerHydration = () => {};
		const hydrationHeld = new Promise<void>((resolve) => (answerHydration = resolve));
		const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
			const url = new URL(String(input), 'http://localhost');
			const ids = url.searchParams.get('id')?.split(',');
			// The request that rebuilds the picks from /autocomplete: answered late.
			if (ids && url.pathname.endsWith('/autocomplete')) await hydrationHeld;
			const results = ids ? rows.filter((r) => ids.includes(r.id)) : rows;
			return {
				ok: true,
				json: async () => ({ count: results.length, next: null, previous: null, results })
			} as Response;
		});
		vi.stubGlobal('fetch', fetchMock);
		field.initial = [];
		const { container } = render(AutocompleteSelect, {
			form,
			field: 'owner',
			multiple: true,
			optionsEndpoint: 'people',
			optionsLabelField: 'str',
			// More rows than the threshold: the field searches as you type.
			lazy: true,
			lazyThreshold: 5
		});
		const button = await waitFor(() => {
			const found = container.querySelector<HTMLButtonElement>(LOOKUP);
			expect(found).not.toBeNull();
			return found as HTMLButtonElement;
		});

		button.click();
		const row = await waitFor(() => {
			const input = document.body.querySelector<HTMLInputElement>(
				'[data-testid="advanced-lookup"] tbody input[aria-label="person7@example.com"]'
			);
			expect(input).not.toBeNull();
			return input as HTMLInputElement;
		});
		row.click();
		document.body
			.querySelector<HTMLButtonElement>('[data-testid="advanced-lookup-apply"]')
			?.click();

		// The field holds the pick and the lookup is closed before the hydration answers.
		await waitFor(() => expect(get(field.value)).toEqual(['p7']));
		await waitFor(() =>
			expect(document.body.querySelector('[data-testid="advanced-lookup"]')).toBeNull()
		);
		const hydrating = () =>
			fetchMock.mock.calls
				.map(([u]) => new URL(String(u), 'http://localhost'))
				.some((u) => u.pathname.endsWith('/autocomplete') && u.searchParams.get('id') === 'p7');
		await waitFor(() => expect(hydrating()).toBe(true));

		// The field is emptied meanwhile: the late answer must not bring the pick back.
		// The chips only: the dropdown list below them still offers the person.
		const chips = () => container.querySelector('ul.selected')?.textContent ?? '';
		expect(chips()).toContain('person7@example.com');
		field.value.set([]);
		await waitFor(() => expect(chips()).not.toContain('person7@example.com'));
		answerHydration();
		await new Promise((r) => setTimeout(r, 50));

		expect(get(field.value)).toEqual([]);
	});

	it('keeps a pick out of the dropdown, whichever payload each option was built from', async () => {
		// The list names a person; /autocomplete only carries the display string.
		const listRows = Array.from({ length: 30 }, (_, i) => ({
			id: `p${i}`,
			name: `Person ${i}`,
			str: `person${i}@example.com`
		}));
		const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
			const url = new URL(String(input), 'http://localhost');
			const autocomplete = url.pathname.endsWith('/autocomplete');
			// The request that would rebuild the picks from /autocomplete never answers.
			if (autocomplete && url.searchParams.has('id')) await new Promise(() => {});
			const results = autocomplete ? listRows.map(({ id, str }) => ({ id, str })) : listRows;
			return {
				ok: true,
				json: async () => ({ count: results.length, next: null, previous: null, results })
			} as Response;
		});
		vi.stubGlobal('fetch', fetchMock);
		field.initial = [];
		const { container } = render(AutocompleteSelect, {
			form,
			field: 'owner',
			multiple: true,
			optionsEndpoint: 'people',
			lazy: true,
			lazyThreshold: 5
		});
		const button = await waitFor(() => {
			const found = container.querySelector<HTMLButtonElement>(LOOKUP);
			expect(found).not.toBeNull();
			return found as HTMLButtonElement;
		});

		button.click();
		const row = await waitFor(() => {
			const input = document.body.querySelector<HTMLInputElement>(
				'[data-testid="advanced-lookup"] tbody input[aria-label="Person 7"]'
			);
			expect(input).not.toBeNull();
			return input as HTMLInputElement;
		});
		row.click();
		document.body
			.querySelector<HTMLButtonElement>('[data-testid="advanced-lookup-apply"]')
			?.click();
		await waitFor(() => expect(get(field.value)).toEqual(['p7']));

		// Open the dropdown: its entries come from /autocomplete.
		const combobox = container.querySelector('input[role="combobox"]') as HTMLInputElement;
		await fireEvent.focus(combobox);
		await fireEvent.click(combobox);
		const offered = () =>
			[...container.querySelectorAll('li[role="option"]')].map((li) => li.textContent?.trim());
		await waitFor(() => expect(offered()).toContain('person6@example.com'), { timeout: 3000 });

		expect(offered()).not.toContain('person7@example.com');
	});
});
