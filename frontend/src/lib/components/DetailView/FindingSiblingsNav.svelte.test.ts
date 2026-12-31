import { fireEvent, render, waitFor } from '@testing-library/svelte';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { goto } from '$app/navigation';
import { page } from '$app/state';
import FindingSiblingsNav from './FindingSiblingsNav.svelte';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('#paraglide/messages.js', () => ({
	m: { next: () => 'Next', previous: () => 'Previous' }
}));
vi.mock('#lib/components/Modals/stores.js', () => ({
	getModalStore: () => ({
		subscribe: (run: (value: unknown[]) => void) => {
			run([]);
			return () => {};
		}
	})
}));

function stubSiblings(body: { previous: string | null; next: string | null }) {
	const fetchMock = vi.fn(
		async () => ({ ok: true, json: async () => body }) as unknown as Response
	);
	vi.stubGlobal('fetch', fetchMock);
	return fetchMock;
}

describe('FindingSiblingsNav', () => {
	beforeEach(() => {
		vi.mocked(goto).mockClear();
		page.url = new URL('http://localhost/findings/current?ordering=severity');
	});

	it('requests the siblings with the carried context and navigates keeping it', async () => {
		const fetchMock = stubSiblings({ previous: 'prev-id', next: 'next-id' });
		const { getByRole } = render(FindingSiblingsNav, { props: { findingId: 'current' } });

		await waitFor(() => expect(getByRole('button', { name: 'Next' })).toBeTruthy());
		expect(fetchMock).toHaveBeenCalledWith('/findings/current/siblings/?ordering=severity');

		await fireEvent.click(getByRole('button', { name: 'Next' }));
		expect(goto).toHaveBeenCalledWith('/findings/next-id?ordering=severity');

		await fireEvent.click(getByRole('button', { name: 'Previous' }));
		expect(goto).toHaveBeenCalledWith('/findings/prev-id?ordering=severity');
	});

	it('disables the button at an end of the list', async () => {
		stubSiblings({ previous: null, next: 'next-id' });
		const { getByRole } = render(FindingSiblingsNav, { props: { findingId: 'current' } });

		const previous = await waitFor(() => getByRole('button', { name: 'Previous' }));
		expect((previous as HTMLButtonElement).disabled).toBe(true);
		expect((getByRole('button', { name: 'Next' }) as HTMLButtonElement).disabled).toBe(false);
	});

	it('navigates with arrow keys but ignores modified arrows', async () => {
		stubSiblings({ previous: 'prev-id', next: 'next-id' });
		const { getByRole } = render(FindingSiblingsNav, { props: { findingId: 'current' } });
		await waitFor(() => getByRole('button', { name: 'Next' }));

		await fireEvent.keyDown(window, { key: 'ArrowRight' });
		expect(goto).toHaveBeenCalledWith('/findings/next-id?ordering=severity');

		vi.mocked(goto).mockClear();
		// Alt+Arrow is browser back/forward: it must not also move between findings.
		await fireEvent.keyDown(window, { key: 'ArrowLeft', altKey: true });
		expect(goto).not.toHaveBeenCalled();
	});

	it('leaves the arrows to a focused tablist (tab switch)', async () => {
		stubSiblings({ previous: 'prev-id', next: 'next-id' });
		const { getByRole } = render(FindingSiblingsNav, { props: { findingId: 'current' } });
		// Wait for the Next button: it renders only once siblings.next is set, so the
		// guard is the only thing that can stop the navigation below.
		await waitFor(() => getByRole('button', { name: 'Next' }));

		const tablist = document.createElement('div');
		tablist.setAttribute('role', 'tablist');
		const tab = document.createElement('button');
		tablist.appendChild(tab);
		document.body.appendChild(tablist);
		await fireEvent.keyDown(tab, { key: 'ArrowRight' });
		expect(goto).not.toHaveBeenCalled();
		tablist.remove();
	});

	it('renders nothing when the finding has no siblings', async () => {
		stubSiblings({ previous: null, next: null });
		const { container } = render(FindingSiblingsNav, { props: { findingId: 'current' } });

		await new Promise((r) => setTimeout(r, 30));
		expect(container.querySelector('[data-testid="finding-siblings-nav"]')).toBeNull();
	});
});
