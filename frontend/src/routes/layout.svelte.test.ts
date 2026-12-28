import { render } from '@testing-library/svelte';
import { flushSync } from 'svelte';
import { afterEach, expect, it, vi } from 'vitest';
import Layout from './+layout.svelte';

const mocks = vi.hoisted(() => ({ position: (): string => '' }));

vi.mock('../app.css', () => ({}));
vi.mock('@fortawesome/fontawesome-free/css/all.min.css', () => ({}));
vi.mock('svelte-sonner', () => ({
	Toaster: (_: unknown, props: { position: string }) => {
		mocks.position = () => props.position;
	}
}));
vi.mock('sveltekit-flash-message', async () => {
	const { writable } = await import('svelte/store');
	return { getFlash: () => writable(undefined) };
});
vi.mock('#lib/components/Toast/stores.js', () => ({
	initializeToastStore: () => {},
	getToastStore: () => ({ trigger: () => {} })
}));
vi.mock('#lib/components/Modals/Modal.svelte', () => ({ default: () => {} }));
vi.mock('#lib/components/Modals/DisplayJSONModal.svelte', () => ({ default: () => {} }));
vi.mock('#lib/components/Modals/CreateModal.svelte', () => ({ default: () => {} }));
vi.mock('#lib/components/Modals/DeleteConfirmModal.svelte', () => ({ default: () => {} }));
vi.mock('#lib/components/Modals/ProblematicScenariosModal.svelte', () => ({ default: () => {} }));

afterEach(() => vi.unstubAllGlobals());

// Below lg dialogs are sheets at the bottom of the screen.
it.each([
	[390, 'top-center'],
	[820, 'top-center'],
	[1023, 'top-center'],
	[1024, 'bottom-right']
])('shows messages away from the bottom sheets at %i px', (width, position) => {
	vi.stubGlobal('matchMedia', (query: string) => ({
		matches: width < Number(/width < ([\d.]+)rem/.exec(query)?.[1]) * 16,
		addEventListener: () => {},
		removeEventListener: () => {}
	}));
	render(Layout);
	flushSync();
	expect(mocks.position()).toBe(position);
});
