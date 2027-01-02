import { fireEvent, render, screen } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { page } from '$app/state';
import ModelTable from './ModelTable.svelte';

// Some of the imported components ask for it while they load
vi.hoisted(() => {
	window.matchMedia ??= (() => ({
		matches: false,
		addEventListener: () => {},
		removeEventListener: () => {}
	})) as unknown as typeof window.matchMedia;
});

// The generated translations are tens of MB and take minutes to load here.
vi.mock('#paraglide/messages.js', () => {
	const messages: object = new Proxy(
		{},
		{
			has: (_, key) => typeof key === 'string' && key !== 'then',
			get: (_, key) => {
				if (typeof key !== 'string' || key === 'then') return undefined;
				return key === 'm' ? messages : () => key;
			}
		}
	);
	return messages;
});

vi.mock('#lib/components/Modals/stores.js', () => ({
	getModalStore: () => ({ trigger: () => {} })
}));
vi.mock('#lib/components/Toast/stores.js', () => ({
	getToastStore: () => ({ trigger: () => {} })
}));

const fields = ['name', 'status', 'category', 'owner', 'effort', 'cost'];
const row = (id: string) => ({
	...Object.fromEntries(fields.map((field) => [field, `${field} ${id}`])),
	meta: { id }
});
const source = {
	head: Object.fromEntries(fields.map((field) => [field, field])),
	body: [row('1'), row('2')],
	meta: [{ id: '1' }, { id: '2' }]
};

let width = 390;
const show = (props = {}) => render(ModelTable, { props: { source, ...props } as any });

beforeEach(() => {
	page.data = { user: { roles: [], permissions: {} } } as any;
	vi.stubGlobal('matchMedia', (query: string) => ({
		matches: width < Number(/width < ([\d.]+)rem/.exec(query)?.[1]) * 16,
		addEventListener: () => {},
		removeEventListener: () => {}
	}));
});
afterEach(() => vi.unstubAllGlobals());

describe('a table below md', () => {
	it('opens and closes the fields after the fourth, card by card', async () => {
		width = 390;
		show();
		const [first, second] = screen.getAllByTestId('card-fields-toggle');
		const hidden = (text: string) =>
			screen.getByText(text).closest('td')!.classList.contains('compact:hidden');
		expect(['owner 1', 'effort 1', 'cost 1'].map(hidden)).toEqual([false, true, true]);

		await fireEvent.click(first);
		expect(first.getAttribute('aria-expanded')).toBe('true');
		expect(second.getAttribute('aria-expanded')).toBe('false');
		expect(['effort 1', 'cost 1', 'effort 2'].map(hidden)).toEqual([false, false, true]);

		await fireEvent.click(first);
		expect(first.getAttribute('aria-expanded')).toBe('false');
		expect(hidden('effort 1')).toBe(true);
	});

	it('puts the name first, the ref_id beside it, and leaves empty fields closed', () => {
		width = 390;
		const keys = ['ref_id', 'status', 'name', 'description', 'owner', 'effort'];
		const head = Object.fromEntries(keys.map((key) => [key, key]));
		const full = Object.fromEntries(keys.map((key) => [key, `${key} 1`]));
		const body = [
			{ ...full, meta: { id: '1' } },
			{ ...full, ref_id: '', status: '--', description: null, meta: { id: '2' } },
			{ ...full, name: '', meta: { id: '3' } }
		];
		show({ source: { head, body, meta: body.map((r) => r.meta) } });
		const cards = [...document.querySelectorAll('tbody tr')].map((card) => {
			const cells = [...card.querySelectorAll<HTMLElement>('td[class*="compact:"]')];
			const keysOf = (test: (cell: HTMLElement) => boolean) =>
				keys.filter((_, i) => test(cells[i]));
			return {
				title: keysOf((cell) => cell.classList.contains('compact:font-semibold')),
				unlabelled: keysOf((cell) => cell.dataset.label === undefined),
				shown: keysOf((cell) => !cell.classList.contains('compact:hidden'))
			};
		});
		expect(cards).toEqual([
			{
				title: ['name'],
				unlabelled: ['ref_id', 'name'],
				shown: ['ref_id', 'status', 'name', 'description']
			},
			{ title: ['name'], unlabelled: ['name'], shown: ['name', 'owner', 'effort'] },
			{
				title: ['ref_id'],
				unlabelled: ['ref_id'],
				shown: ['ref_id', 'status', 'description', 'owner']
			}
		]);
	});

	it('has no menu button on a row without an identifier', () => {
		width = 390;
		const body = [row('1'), { ...row('2'), meta: {} }];
		show({ source: { ...source, body, meta: body.map((r) => r.meta) } });
		expect(screen.getAllByTestId('tablerow-menu-button')).toHaveLength(1);
	});

	it('has no button for more fields when all of them are on the card', () => {
		width = 390;
		show({ fields: fields.slice(0, 4) });
		expect(screen.getByText('owner 1')).toBeTruthy();
		expect(screen.queryByTestId('card-fields-toggle')).toBeNull();
	});

	it('opens the row menu from a button', async () => {
		width = 390;
		show();
		const opened = vi.fn((event: Event) => event.preventDefault());
		document.addEventListener('contextmenu', opened);
		await fireEvent.click(screen.getAllByTestId('tablerow-menu-button')[0]);
		document.removeEventListener('contextmenu', opened);
		expect(opened).toHaveBeenCalledTimes(1);
	});
});

it('keeps the rows of a table from md upwards', () => {
	width = 768;
	show();
	expect(screen.getByText('cost 1')).toBeTruthy();
	expect(screen.queryByTestId('card-fields-toggle')).toBeNull();
});

describe('an empty table', () => {
	const empty = { source: { ...source, body: [], meta: [] } };
	const onEmptyAdd = vi.fn();

	it.each([
		['the search', () => screen.getByTestId('search-input')],
		['a column filter', () => screen.getByLabelText('Filter by name')]
	])('offers to create only when nothing narrows it, and clears %s', async (_, field) => {
		const fetched = vi.fn(async (_url: string) => Response.json({ count: 0, results: [] }));
		vi.stubGlobal('fetch', fetched);
		page.data = { user: { roles: [], permissions: {}, permission_sets: [['add_asset']] } } as any;
		const props = { URLModel: 'assets', onEmptyAdd, thFilter: true, thFilterFields: ['name'] };
		show({ ...empty, ...props });
		await screen.findByTestId('table-empty-add', {}, { timeout: 3000 });

		const input = field() as HTMLInputElement;
		await fireEvent.input(input, { target: { value: 'zzz' } });
		await vi.waitFor(() => expect(String(fetched.mock.lastCall)).toContain('zzz'));
		await screen.findByText('noResults');
		expect(screen.queryByTestId('table-empty-add')).toBeNull();

		await fireEvent.click(screen.getByTestId('table-empty-clear'));
		await screen.findByTestId('table-empty-add');
		expect(input.value).toBe('');
		expect(String(fetched.mock.lastCall)).not.toContain('zzz');
	});

	it('offers to create only to someone who may', async () => {
		vi.stubGlobal('fetch', async () => Response.json({ count: 0, results: [] }));
		const props = { ...empty, URLModel: 'assets', onEmptyAdd };
		const { unmount } = show(props);
		await screen.findByText('noEntriesFound', {}, { timeout: 3000 });
		expect(screen.queryByTestId('table-empty-add')).toBeNull();
		unmount();

		page.data = { user: { roles: [], permissions: {}, permission_sets: [['add_asset']] } } as any;
		show(props);
		await fireEvent.click(await screen.findByTestId('table-empty-add', {}, { timeout: 3000 }));
		expect(onEmptyAdd).toHaveBeenCalledOnce();
	});
});
