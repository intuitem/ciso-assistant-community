import { render } from '@testing-library/svelte';
import { tick } from 'svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
	afterNavigate: undefined as undefined | ((navigation: { type: string }) => void),
	small: true,
	resize: (_small: boolean) => {}
}));

vi.mock('$app/navigation', () => ({
	afterNavigate: (fn: (navigation: { type: string }) => void) => (mocks.afterNavigate = fn),
	refreshAll: async () => {}
}));
vi.mock('$app/state', () => ({ page: { data: { user: { accessible_domains: [] } } } }));
vi.mock('sveltekit-flash-message', () => ({ getFlash: () => ({ set: () => {} }) }));
vi.mock('#lib/components/Modals/stores.js', () => ({ getModalStore: () => ({}) }));
vi.mock('#lib/components/Modals/FirstLoginModal.svelte', () => ({ default: () => {} }));
vi.mock('#lib/utils/breadcrumbs.js', () => ({ breadcrumbs: {}, goto: async () => {} }));
vi.mock('#lib/utils/stores.js', async () => {
	const { writable } = await import('svelte/store');
	return {
		driverInstance: writable(null),
		tableHandlers: writable({}),
		getStartedTrigger: writable(false)
	};
});
vi.mock('#lib/utils/viewport.js', async () => {
	const { readable } = await import('svelte/store');
	return {
		isBelowMd: readable(false, (set) => {
			mocks.resize = set;
			set(mocks.small);
		})
	};
});
vi.mock('#paraglide/messages.js', () => ({
	m: new Proxy({}, { get: (_, key) => () => String(key) })
}));
vi.mock('./SideBarHeader.svelte', () => ({ default: () => {} }));
vi.mock('./SideBarNavigation.svelte', () => ({ default: () => {} }));
vi.mock('./SideBarFooter.svelte', () => ({ default: () => {} }));
vi.mock('./SideBarToggle.svelte', () => ({ default: () => {} }));

import SideBar from './SideBar.svelte';

/** A layout around the sidebar: header with the menu button, and the page. */
async function openSideBar({ small }: { small: boolean }) {
	mocks.small = small;
	const layout = document.createElement('div');
	document.body.append(layout);
	const { rerender, getByTestId } = render(SideBar, {
		target: layout,
		props: { open: false, sideBarVisibleItems: {} }
	});
	layout.insertAdjacentHTML(
		'beforeend',
		'<header><button id="sidebar-menu-btn"></button></header><main></main>'
	);
	mocks.afterNavigate?.({ type: 'enter' });
	await rerender({ open: true });
	return {
		header: layout.querySelector('header') as HTMLElement,
		main: layout.querySelector('main') as HTMLElement,
		menuButton: layout.querySelector('#sidebar-menu-btn') as HTMLElement,
		aside: getByTestId('sidebar').querySelector('aside') as HTMLElement,
		closeButton: getByTestId('sidebar-close-btn')
	};
}

afterEach(() => {
	document.body.innerHTML = '';
	document.body.style.overflow = '';
});

describe('SideBar', () => {
	it('takes the focus and puts the page out of reach while the drawer is open', async () => {
		const { header, main, closeButton } = await openSideBar({ small: true });
		expect(document.activeElement).toBe(closeButton);
		expect(header.inert).toBe(true);
		expect(main.inert).toBe(true);
		expect(document.body.style.overflow).toBe('hidden');
	});

	it.each(['close button', 'Escape'])('gives the page and the focus back: %s', async (way) => {
		const { header, main, menuButton, aside, closeButton } = await openSideBar({ small: true });
		if (way === 'Escape') window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
		else closeButton.click();
		await tick();
		await tick();
		expect(aside.inert).toBe(true);
		expect(header.inert).toBe(false);
		expect(main.inert).toBe(false);
		expect(document.body.style.overflow).toBe('');
		expect(document.activeElement).toBe(menuButton);
	});

	it('closes instead of taking over the page when the window becomes narrow', async () => {
		const { main, aside } = await openSideBar({ small: false });
		const input = main.appendChild(document.createElement('input'));
		input.focus();
		mocks.resize(true);
		await tick();
		await tick();
		expect(aside.inert).toBe(true);
		expect(main.inert).toBeFalsy();
		expect(document.activeElement).toBe(input);
	});

	it('leaves page and focus alone in a wide window', async () => {
		const { header, main, closeButton } = await openSideBar({ small: false });
		expect(document.activeElement).not.toBe(closeButton);
		expect(header.inert).toBeFalsy();
		expect(main.inert).toBeFalsy();
		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
		await tick();
		expect(document.body.style.overflow).toBe('');
	});
});
