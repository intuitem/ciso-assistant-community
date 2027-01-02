import { render } from '@testing-library/svelte';
import { tick } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getStartedTrigger } from '#lib/utils/stores.js';

const mocks = vi.hoisted(() => ({
	afterNavigate: undefined as undefined | ((navigation: { type: string }) => void),
	small: true,
	user: { accessible_domains: [] } as Record<string, any>,
	openDialog: vi.fn(),
	resize: (_small: boolean) => {}
}));

vi.mock('$app/navigation', () => ({
	afterNavigate: (fn: (navigation: { type: string }) => void) => (mocks.afterNavigate = fn),
	refreshAll: async () => {}
}));
vi.mock('$app/state', () => ({
	page: {
		data: {
			get user() {
				return mocks.user;
			}
		}
	}
}));
vi.mock('sveltekit-flash-message', () => ({ getFlash: () => ({ set: () => {} }) }));
vi.mock('#lib/components/Modals/stores.js', () => ({
	getModalStore: () => ({ triggerLater: () => mocks.openDialog })
}));
vi.mock('#lib/components/Modals/FirstLoginModal.svelte', () => ({ default: () => {} }));
vi.mock('#lib/utils/breadcrumbs.js', () => ({ breadcrumbs: {}, goto: async () => {} }));
vi.mock('#lib/utils/stores.js', async () => {
	const { writable } = await import('svelte/store');
	return {
		driverInstance: writable(null),
		tableHandlers: writable({}),
		lastAccordionItem: writable([]),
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

describe('welcome window', () => {
	const shownCookie = (value: string) =>
		(document.cookie = `show_first_login_modal=${value}; path=/`);

	beforeEach(() => {
		mocks.openDialog.mockClear();
		shownCookie('; max-age=0');
	});

	afterEach(() => {
		mocks.user = { accessible_domains: [] };
		vi.unstubAllGlobals();
	});

	async function logIn(user: Record<string, any>, cookie?: string) {
		mocks.user = { is_admin: true, accessible_domains: [], ...user };
		if (cookie) shownCookie(cookie);
		await openSideBar({ small: false });
		await new Promise((resolve) => setTimeout(resolve));
		return mocks.openDialog.mock.calls.length > 0;
	}

	it('opens after any kind of login', async () => {
		expect(await logIn({})).toBe(true);
	});

	it.each([
		['already shown since the login', {}, 'false'],
		['not wanted any more', { preferences: { ui: { onboarding_dismissed: true } } }, 'true'],
		['work has started', { accessible_domains: ['a'] }, 'true'],
		['not an administrator', { is_admin: false }, 'true']
	])('stays closed: %s', async (_, user, cookie) => {
		expect(await logIn(user, cookie)).toBe(false);
	});

	const offered = () =>
		mocks.openDialog.mock.calls[0][0].component.props.actions.map((a: any) => a.testId);
	const admin = {
		root_folder_id: 'root',
		domain_permissions: { root: 0 },
		permission_sets: [['add_folder', 'change_globalsettings']]
	};

	it('offers a new administrator the setup, the demo and the modules', async () => {
		await logIn(admin);
		expect(offered()).toEqual(['first-login-setup', 'first-login-demo', 'first-login-modules']);
	});

	it.each([
		[
			'everything to an administrator',
			{ ...admin, accessible_domains: ['a'] },
			['first-login-setup', 'first-login-tour', 'first-login-demo', 'first-login-modules']
		],
		[
			'only what they may do to others',
			{
				...admin,
				is_admin: false,
				domain_permissions: { a: 0 },
				permission_sets: [['add_folder']],
				accessible_domains: ['a']
			},
			['first-login-journeys', 'first-login-tour', 'first-login-modules']
		],
		[
			'no modules to a third party',
			{ is_admin: false, is_third_party: true },
			['first-login-journeys', 'first-login-tour']
		]
	])('Get Started offers %s', async (_, user, expected) => {
		vi.stubGlobal(
			'fetch',
			vi.fn(async () => new Response('{}'))
		);
		await logIn(user);
		getStartedTrigger.set(true);
		await vi.waitFor(() => expect(mocks.openDialog).toHaveBeenCalled());
		expect(offered()).toEqual(expected);
	});

	it.each([
		['everyone', admin, 'customizeFeatureFlagsDescription'],
		['themselves', { is_admin: false }, 'customizeMyModulesDescription']
	])('says the modules change for %s', async (_, user, expected) => {
		vi.stubGlobal(
			'fetch',
			vi.fn(async () => new Response('{}'))
		);
		await logIn({ ...user, accessible_domains: ['a'] });
		getStartedTrigger.set(true);
		await vi.waitFor(() => expect(mocks.openDialog).toHaveBeenCalled());
		const { actions } = mocks.openDialog.mock.calls[0][0].component.props;
		expect(actions.at(-1).description).toBe(expected);
	});

	it('saves the choice not to see it again', async () => {
		const request = vi.fn(async () => new Response());
		vi.stubGlobal('fetch', request);
		await logIn({});
		expect(request).not.toHaveBeenCalled();
		mocks.openDialog.mock.calls[0][0].component.props.setDismissed(true);
		expect(request).toHaveBeenCalledWith(
			'/fe-api/user-preferences',
			expect.objectContaining({ body: JSON.stringify({ ui: { onboarding_dismissed: true } }) })
		);
	});
});
