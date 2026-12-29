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

describe('a table below lg', () => {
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

	it('labels the first field unless it reads as a title', () => {
		width = 390;
		const head = { ref_id: 'ref_id', status: 'status' };
		const body = [
			{ ref_id: 'R.1', status: 'open', meta: { id: '1' } },
			{ ref_id: '', status: 'open', meta: { id: '2' } }
		];
		const firstLabels = () =>
			[...document.querySelectorAll('tbody tr')].map(
				(card) => card.querySelector<HTMLElement>('td:has([data-testid])')!.dataset.label
			);
		const { unmount } = show({ source: { head, body, meta: body.map((r) => r.meta) } });
		expect(firstLabels()).toEqual([undefined, 'ref_id']);
		unmount();
		show({ source: { ...source, head: { status: 'status', name: 'name' } } });
		expect(firstLabels()).toEqual(['status', 'status']);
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

it('keeps the rows of a table from lg upwards', () => {
	width = 1024;
	show();
	expect(screen.getByText('cost 1')).toBeTruthy();
	expect(screen.queryByTestId('card-fields-toggle')).toBeNull();
});
