import { fireEvent, render, waitFor } from '@testing-library/svelte';
import type { ComponentProps } from 'svelte';
import { get } from 'svelte/store';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import AdvancedLookup, { type LookupOption } from './AdvancedLookup.svelte';
import { tableColumnWidths } from '#lib/utils/stores.js';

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

// The generated translations are tens of MB: every message echoes its key.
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

// What the filter rail mounts for the test model: it renders nothing and hands
// its props over, so a test can report a filter value as a real widget would.
type FilterProps = { onChange: (value: unknown) => void };
const filterProps = vi.hoisted(() => ({ latest: undefined as FilterProps | undefined }));

vi.mock('#lib/utils/table.js', async (importOriginal) => {
	const original = await importOriginal<typeof import('#lib/utils/table.js')>();
	const FilterStub = (_anchor: unknown, props: FilterProps) => {
		filterProps.latest = props;
	};
	return {
		...original,
		listViewFields: {
			...original.listViewFields,
			// A model of the test's own: three plain columns, one multi-value column.
			widgets: {
				head: ['name', 'status', 'owner'],
				body: ['name', 'status', 'owner'],
				filters: { status: { component: FilterStub, props: { label: 'status' } } }
			}
		}
	};
});

// jsdom has the <dialog> element but not its modal behaviour.
beforeAll(() => {
	HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
		this.setAttribute('open', '');
	};
	HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
		this.removeAttribute('open');
	};
});

type Row = { id: string; name: string; status: string; owner: { str: string }[] };

const widget = (n: number): Row => ({
	id: `w${n}`,
	name: `Widget ${String(n).padStart(2, '0')}`,
	status: 'active',
	owner: [{ str: 'alice@example.com' }]
});
const WIDGETS = Array.from({ length: 30 }, (_, i) => widget(i + 1));

/** A paginated list endpoint over WIDGETS; records every URL it was asked for. */
function stubListEndpoint(rows: Record<string, unknown>[] = WIDGETS) {
	const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
		const url = new URL(String(input), 'http://localhost');
		const limit = Number(url.searchParams.get('limit') ?? rows.length);
		const offset = Number(url.searchParams.get('offset') ?? 0);
		const search = url.searchParams.get('search')?.toLowerCase();
		const matching = search
			? rows.filter((row) => String(row.name).toLowerCase().includes(search))
			: rows;
		return {
			ok: true,
			json: async () => ({
				count: matching.length,
				next: null,
				previous: null,
				results: matching.slice(offset, offset + limit)
			})
		} as Response;
	});
	vi.stubGlobal('fetch', fetchMock);
	return fetchMock;
}

const requests = (fetchMock: ReturnType<typeof stubListEndpoint>) =>
	fetchMock.mock.calls.map(([input]) => new URL(String(input), 'http://localhost'));

const toOption = (row: Record<string, unknown>): LookupOption => ({
	value: String(row.id),
	label: String(row.name)
});

function open(props: Partial<ComponentProps<typeof AdvancedLookup>> = {}) {
	const onApply = vi.fn();
	const onClose = vi.fn();
	render(AdvancedLookup, {
		title: 'Widgets',
		endpoint: '/widgets',
		selected: [],
		multiple: true,
		clearable: true,
		toOption,
		onApply,
		onClose,
		...props
	});
	// The dialog moves itself to <body>, out of the rendered container.
	const dialog = document.body.querySelector<HTMLDialogElement>('[data-testid="advanced-lookup"]');
	if (!dialog) throw new Error('the lookup dialog did not open');
	const rowInput = (label: string) =>
		dialog.querySelector<HTMLInputElement>(`tbody input[aria-label="${label}"]`);
	const listed = (label: string) =>
		waitFor(() => {
			const input = rowInput(label);
			expect(input).not.toBeNull();
			return input as HTMLInputElement;
		});
	const button = (label: string) =>
		dialog.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`);
	const apply = () =>
		fireEvent.click(dialog.querySelector('[data-testid="advanced-lookup-apply"]') as Element);
	const applied = (): string[] =>
		(onApply.mock.calls.at(-1)?.[0] as LookupOption[]).map((option) => String(option.value));
	return { dialog, onApply, onClose, rowInput, listed, button, apply, applied };
}

afterEach(() => {
	vi.unstubAllGlobals();
	vi.useRealTimers();
	filterProps.latest = undefined;
	tableColumnWidths.set({});
	document.body.querySelectorAll('dialog').forEach((dialog) => dialog.remove());
});

describe('AdvancedLookup on a multi-select', () => {
	it('starts from the field value and keeps the picks made on other pages', async () => {
		const fetchMock = stubListEndpoint();
		const lookup = open({ selected: [{ value: 'w3', label: 'Widget 03' }] });

		expect((await lookup.listed('Widget 03')).checked).toBe(true);
		await fireEvent.click(await lookup.listed('Widget 01'));
		await fireEvent.click(lookup.button('next') as Element);
		await fireEvent.click(await lookup.listed('Widget 26'));
		await lookup.apply();

		expect(requests(fetchMock).at(-1)?.searchParams.get('offset')).toBe('25');
		expect(lookup.applied().sort()).toEqual(['w1', 'w26', 'w3']);
		expect(lookup.onClose).not.toHaveBeenCalled();
	});

	it('drops the previous rows when a page fails to load', async () => {
		const fetchMock = stubListEndpoint();
		const { dialog } = open();
		await waitFor(() => expect(dialog.querySelectorAll('tbody tr')).toHaveLength(25));

		fetchMock.mockResolvedValueOnce({ ok: false, status: 500 } as Response);
		await fireEvent.click(dialog.querySelector('[aria-label="next"]') as HTMLElement);

		await waitFor(() => expect(dialog.textContent).toContain('error'));
		expect(dialog.querySelectorAll('tbody tr')).toHaveLength(0);
	});

	it('ticks and unticks the whole page from the header', async () => {
		stubListEndpoint();
		const lookup = open();
		await lookup.listed('Widget 01');
		const all = lookup.dialog.querySelector('thead input[type="checkbox"]') as HTMLInputElement;

		await fireEvent.click(all);
		await lookup.apply();
		expect(lookup.applied()).toHaveLength(25);

		await fireEvent.click(all);
		await lookup.apply();
		expect(lookup.applied()).toEqual([]);
	});

	it('lists the selection and removes an item from it', async () => {
		stubListEndpoint();
		const lookup = open({
			selected: [
				{ value: 'w3', label: 'Widget 03' },
				{ value: 'gone', label: 'Not on any page' }
			]
		});
		await lookup.listed('Widget 01');

		const selectionTab = [...lookup.dialog.querySelectorAll('button')].find((b) =>
			b.textContent?.includes('advancedLookupSelection (2)')
		);
		await fireEvent.click(selectionTab as Element);
		const list = lookup.dialog.querySelector('[data-testid="advanced-lookup-selection"]');
		expect(list?.textContent).toContain('Not on any page');

		await fireEvent.click(lookup.button('remove Not on any page') as Element);
		await lookup.apply();

		expect(lookup.applied()).toEqual(['w3']);
	});

	it('leaves the field alone on cancel', async () => {
		stubListEndpoint();
		const lookup = open();
		await fireEvent.click(await lookup.listed('Widget 01'));

		const cancel = [...lookup.dialog.querySelectorAll('button')].find(
			(b) => b.textContent?.trim() === 'cancel'
		);
		await fireEvent.click(cancel as Element);

		expect(lookup.onClose).toHaveBeenCalledTimes(1);
		expect(lookup.onApply).not.toHaveBeenCalled();
	});

	it('closes on a backdrop click, not on a text selection released outside', async () => {
		stubListEndpoint();
		const { dialog, onClose } = open();
		const search = dialog.querySelector('input[type="search"]') as Element;

		await fireEvent.mouseDown(search);
		await fireEvent.click(dialog);
		expect(onClose).not.toHaveBeenCalled();

		await fireEvent.mouseDown(dialog);
		await fireEvent.click(dialog);
		expect(onClose).toHaveBeenCalledTimes(1);
	});

	it('does not apply an empty selection on a required field', async () => {
		stubListEndpoint();
		const lookup = open({ clearable: false, selected: [{ value: 'w1', label: 'Widget 01' }] });
		await fireEvent.click(await lookup.listed('Widget 01'));

		const apply = lookup.dialog.querySelector('[data-testid="advanced-lookup-apply"]');
		expect(apply).toHaveProperty('disabled', true);

		await fireEvent.click(await lookup.listed('Widget 02'));
		await lookup.apply();
		expect(lookup.applied()).toEqual(['w2']);
	});

	it('does not list a row the field cannot hold', async () => {
		stubListEndpoint();
		const lookup = open({
			toOption: (row) => (row.id === 'w2' ? undefined : toOption(row))
		});

		await lookup.listed('Widget 01');
		expect(lookup.rowInput('Widget 02')).toBeNull();
	});
});

describe('AdvancedLookup on a single-select', () => {
	it('holds one pick: another row replaces it', async () => {
		stubListEndpoint();
		const lookup = open({ multiple: false, selected: [{ value: 'w3', label: 'Widget 03' }] });

		const current = await lookup.listed('Widget 03');
		expect(current.type).toBe('radio');
		expect(current.checked).toBe(true);
		expect(lookup.dialog.querySelector('thead input')).toBeNull();

		await fireEvent.click(await lookup.listed('Widget 05'));
		const chip = lookup.dialog.querySelector('[data-testid="advanced-lookup-pick"]');
		expect(chip?.textContent).toContain('Widget 05');
		await lookup.apply();

		expect(lookup.applied()).toEqual(['w5']);
	});

	it('clears the pick of an optional field', async () => {
		stubListEndpoint();
		const lookup = open({ multiple: false, selected: [{ value: 'w3', label: 'Widget 03' }] });
		await lookup.listed('Widget 03');

		await fireEvent.click(lookup.button('clearSelection') as Element);
		await lookup.apply();

		expect(lookup.applied()).toEqual([]);
	});

	it('offers no way to clear a required field', async () => {
		stubListEndpoint();
		const lookup = open({
			multiple: false,
			clearable: false,
			selected: [{ value: 'w3', label: 'Widget 03' }]
		});
		await lookup.listed('Widget 03');

		expect(lookup.dialog.querySelector('[data-testid="advanced-lookup-pick"]')).not.toBeNull();
		expect(lookup.button('clearSelection')).toBeNull();
	});

	it('picks and applies on a double click', async () => {
		stubListEndpoint();
		const lookup = open({ multiple: false });
		const row = (await lookup.listed('Widget 07')).closest('tr') as Element;

		await fireEvent.dblClick(row);

		expect(lookup.applied()).toEqual(['w7']);
	});
});

describe('AdvancedLookup query', () => {
	it('searches from the first page, once the typing pauses', async () => {
		const fetchMock = stubListEndpoint();
		const lookup = open();
		await lookup.listed('Widget 01');
		await fireEvent.click(lookup.button('next') as Element);
		await lookup.listed('Widget 26');

		const search = lookup.dialog.querySelector('input[type="search"]') as HTMLInputElement;
		await fireEvent.input(search, { target: { value: 'widget 1' } });

		await waitFor(() => expect(requests(fetchMock).at(-1)?.searchParams.has('search')).toBe(true));
		const last = requests(fetchMock).at(-1) as URL;
		expect(last.searchParams.get('search')).toBe('widget 1');
		expect(last.searchParams.get('offset')).toBe('0');
		await lookup.listed('Widget 10');
		expect(lookup.rowInput('Widget 26')).toBeNull();
	});

	it('sorts through the API: ascending, descending, then back to the default', async () => {
		const fetchMock = stubListEndpoint();
		const lookup = open();
		await lookup.listed('Widget 01');
		const header = [...lookup.dialog.querySelectorAll('thead button')].find(
			(b) => b.textContent?.trim() === 'name'
		) as Element;
		const ordering = () => requests(fetchMock).at(-1)?.searchParams.get('ordering');

		await fireEvent.click(header);
		expect(ordering()).toBe('name');
		await fireEvent.click(header);
		expect(ordering()).toBe('-name');
		await fireEvent.click(header);
		expect(ordering()).toBeNull();
	});

	it('offers no sort on a multi-value column, which the API cannot order', async () => {
		stubListEndpoint();
		const lookup = open();
		await lookup.listed('Widget 01');

		const headers = [...lookup.dialog.querySelectorAll('thead th')].slice(1);
		const sortable = (label: string) =>
			headers.find((th) => th.textContent?.trim() === label)?.querySelector('button') !== null;
		await waitFor(() => expect(sortable('owner')).toBe(false));
		expect(sortable('name')).toBe(true);
		expect(sortable('status')).toBe(true);
	});

	it('shows the label alone, unsorted, for a model without list columns', async () => {
		stubListEndpoint();
		const lookup = open({ endpoint: '/widgets/autocomplete' });
		await lookup.listed('Widget 01');

		expect(lookup.dialog.querySelectorAll('thead th')).toHaveLength(2);
		expect(lookup.dialog.querySelector('thead button')).toBeNull();
		expect([...lookup.dialog.querySelectorAll('button')].map((b) => b.textContent)).not.toContain(
			'filters'
		);
	});

	it('sends a filter value and goes back to the first page', async () => {
		const fetchMock = stubListEndpoint();
		const lookup = open();
		await lookup.listed('Widget 01');
		await fireEvent.click(lookup.button('next') as Element);
		await lookup.listed('Widget 26');

		filterProps.latest?.onChange([{ value: 'active' }, { value: 'on_hold' }]);

		await waitFor(() => expect(requests(fetchMock).at(-1)?.searchParams.has('status')).toBe(true));
		const last = requests(fetchMock).at(-1) as URL;
		expect(last.searchParams.getAll('status')).toEqual(['active', 'on_hold']);
		expect(last.searchParams.get('offset')).toBe('0');
	});

	it('keeps the scope of the field and drops the filter it already fixes', async () => {
		const fetchMock = stubListEndpoint();
		const lookup = open({ endpoint: '/widgets?status=active' });
		await lookup.listed('Widget 01');

		expect(requests(fetchMock).at(-1)?.searchParams.get('status')).toBe('active');
		expect(filterProps.latest).toBeUndefined();
	});
});

describe('AdvancedLookup Escape key', () => {
	const escape = (target: Element) => {
		const event = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true });
		target.dispatchEvent(event);
		return event;
	};
	// What the browser sends a modal dialog when Escape is not spent elsewhere.
	const cancel = (dialog: Element) =>
		dialog.dispatchEvent(new Event('cancel', { cancelable: true }));

	it('clears a search text first, and only then closes the lookup', async () => {
		stubListEndpoint();
		const lookup = open();
		await fireEvent.click(await lookup.listed('Widget 01'));
		const search = lookup.dialog.querySelector('input[type="search"]') as HTMLInputElement;
		await fireEvent.input(search, { target: { value: 'widget' } });

		const first = escape(search);
		cancel(lookup.dialog);

		expect(first.defaultPrevented).toBe(true);
		expect(lookup.onClose).not.toHaveBeenCalled();
		await waitFor(() => expect(search.value).toBe(''));

		// The key is spent for one keystroke only.
		await new Promise((resolve) => setTimeout(resolve));
		const second = escape(search);
		cancel(lookup.dialog);

		expect(second.defaultPrevented).toBe(false);
		expect(lookup.onClose).toHaveBeenCalledTimes(1);
		expect(lookup.onApply).not.toHaveBeenCalled();
	});

	it('closes an open dropdown of the filter rail without closing the lookup', async () => {
		stubListEndpoint();
		const lookup = open();
		await lookup.listed('Widget 01');
		// An open svelte-multiselect, as a filter widget renders it.
		const dropdown = document.createElement('div');
		dropdown.className = 'multiselect open';
		const input = dropdown.appendChild(document.createElement('input'));
		lookup.dialog.appendChild(dropdown);

		const event = escape(input);
		cancel(lookup.dialog);

		expect(event.defaultPrevented).toBe(true);
		expect(lookup.onClose).not.toHaveBeenCalled();
	});

	it('does not reach the modal the form sits in', async () => {
		stubListEndpoint();
		const lookup = open();
		await lookup.listed('Widget 01');
		// The app's modal closes on a keydown that reaches the window.
		const outer = vi.fn();
		window.addEventListener('keydown', outer);

		escape(lookup.dialog.querySelector('input[type="search"]') as Element);
		window.removeEventListener('keydown', outer);

		expect(outer).not.toHaveBeenCalled();
	});
});

describe('AdvancedLookup column widths', () => {
	// jsdom lays nothing out: every header cell measures 200 px, the tick column 40.
	function layout() {
		vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
			this: HTMLElement
		) {
			const width = this.dataset.column === '__select' ? 40 : 200;
			return {
				width,
				height: 36,
				top: 0,
				left: 0,
				right: width,
				bottom: 36,
				x: 0,
				y: 0
			} as DOMRect;
		});
	}
	const pointer = (type: string, clientX: number) =>
		new MouseEvent(type, { bubbles: true, cancelable: true, button: 0, clientX });

	async function opened() {
		const fetchMock = stubListEndpoint();
		// jsdom rejects a capture for the synthetic events below, which carry no active pointer.
		vi.spyOn(Element.prototype, 'setPointerCapture').mockImplementation(() => {});
		const lookup = open();
		await lookup.listed('Widget 01');
		const handle = (column: string) =>
			lookup.dialog.querySelector(`[data-testid="column-resizer-${column}"]`) as HTMLElement;
		const table = () =>
			lookup.dialog.querySelector('[data-testid="advanced-lookup-table"]') as HTMLElement;
		const widths = () => [...table().querySelectorAll('col')].map((col) => col.style.width);
		return { ...lookup, fetchMock, handle, table, widths };
	}

	afterEach(() => vi.restoreAllMocks());

	it('keeps the automatic layout until a column is resized', async () => {
		const lookup = await opened();

		expect(lookup.widths()).toEqual([]);
		expect(lookup.table().style.width).toBe('');
		expect(lookup.handle('name').getAttribute('role')).toBe('separator');
		// A focusable separator without a value is an accessibility violation.
		expect(lookup.handle('name').getAttribute('aria-valuenow')).toBe('40');
	});

	it('widens the dragged column, leaves the others, and saves once the drag ends', async () => {
		layout();
		const lookup = await opened();
		const handle = lookup.handle('name');
		const asked = lookup.fetchMock.mock.calls.length;

		await fireEvent(handle, pointer('pointerdown', 300));
		await fireEvent(handle, pointer('pointermove', 420));

		// The last column has no width of its own: it takes the room left on the right.
		expect(lookup.widths()).toEqual(['40px', '320px', '200px', '']);
		expect(lookup.table().style.width).toBe('760px');
		expect(lookup.table().style.minWidth).toBe('100%');
		expect(localStorage.getItem('tableColumnWidths') ?? '{}').not.toContain('lookup|widgets');

		await fireEvent(handle, pointer('pointerup', 420));
		await fireEvent.click(handle);

		expect(JSON.parse(localStorage.getItem('tableColumnWidths') as string)).toMatchObject({
			'lookup|widgets': { widths: { name: 320, status: 200 }, base: { name: 200 } }
		});
		// The drag is not a click on the header: nothing was sorted or fetched again.
		expect(lookup.fetchMock.mock.calls.length).toBe(asked);
	});

	it('resizes with the arrow keys and resets on a double click', async () => {
		layout();
		const lookup = await opened();
		const handle = lookup.handle('status');

		await fireEvent.keyDown(handle, { key: 'ArrowRight' });
		await fireEvent.keyDown(handle, { key: 'ArrowRight' });
		await fireEvent.keyDown(handle, { key: 'ArrowLeft' });
		expect(handle.getAttribute('aria-valuenow')).toBe('200');
		expect(lookup.widths()).toEqual(['40px', '200px', '216px', '']);

		await fireEvent.dblClick(handle);
		expect(lookup.widths()).toEqual([]);
		expect(get(tableColumnWidths)).toEqual({});
	});

	it('opens with the widths saved for this kind of object', async () => {
		tableColumnWidths.set({
			'lookup|widgets': {
				widths: { __select: 40, name: 500, status: 120, owner: 150 },
				base: { __select: 40, name: 200, status: 200, owner: 200 }
			},
			'lookup|gadgets': { widths: { name: 90 }, base: { name: 200 } }
		});

		const lookup = await opened();

		expect(lookup.widths()).toEqual(['40px', '500px', '120px', '']);
		expect(lookup.table().style.width).toBe('810px');
	});
});
