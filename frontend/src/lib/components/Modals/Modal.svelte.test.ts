import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { expect, it, vi } from 'vitest';
import { onNavigate } from '$app/navigation';
import Modal from './Modal.svelte';
import { modalService, type ModalComponent, type ModalSettings } from './stores';
import ValidationFlowActionModal from './ValidationFlowActionModal.svelte';

// jsdom has neither; the first is read when Modal is imported.
vi.hoisted(() => {
	window.matchMedia ??= () => ({ matches: false, addEventListener() {} }) as any;
	Element.prototype.animate ??= () => {
		const animation = { cancel() {}, onfinish: () => {} };
		queueMicrotask(() => animation.onfinish());
		return animation as any;
	};
});

// Keeps the callback Modal registers, so a test can play a navigation.
vi.mock('$app/navigation', async (original) => ({ ...(await original()), onNavigate: vi.fn() }));

function setup() {
	const store = modalService();
	render(Modal, { props: { transitions: false }, context: new Map([['modalStore', store]]) });
	return store;
}

const dialog = (props = {}, response = vi.fn()): ModalSettings => ({
	type: 'component',
	response,
	component: {
		ref: ValidationFlowActionModal,
		props: { action: 'skip', onConfirm: async () => {}, onSuccess: vi.fn(), ...props }
	}
});
const notes = () => screen.findByRole<HTMLTextAreaElement>('textbox');

it('shows a dialog opened while the page mounts, as the first login does', async () => {
	const store = modalService();
	let opened = false;
	// Opened by an effect of the same mount, before Modal has caught up with the store.
	const stop = $effect.root(() => {
		$effect(() => {
			if (opened) return;
			opened = true;
			store.trigger(dialog({ initialNotes: 'welcome' }));
		});
		render(Modal, { props: { transitions: false }, context: new Map([['modalStore', store]]) });
	});
	expect((await notes()).value).toBe('welcome');
	stop();
});

it('finds a dialog registered by name', async () => {
	const store = modalService();
	const { component, ...settings } = dialog({ initialNotes: 'by name' });
	render(Modal, {
		props: { transitions: false, components: { known: component as ModalComponent } },
		context: new Map([['modalStore', store]])
	});
	store.trigger({ ...settings, component: 'known' });
	expect((await notes()).value).toBe('by name');
});

it('starts each dialog afresh, even two of the same kind', async () => {
	const store = setup();
	store.trigger(dialog({ initialNotes: 'first' }));
	store.trigger(dialog({ initialNotes: 'second' }));
	expect((await notes()).value).toBe('first');
	store.close();
	await waitFor(async () => expect((await notes()).value).toBe('second'));
});

it.each([true, false])(
	'a dialog left while it saves never closes another one (one open: %s)',
	async (anotherIsOpen) => {
		const store = setup();
		const saved = Promise.withResolvers<void>();
		const onSuccess = vi.fn();
		const answer = vi.fn();
		store.trigger(
			dialog({ initialNotes: 'Pilot', onConfirm: () => saved.promise, onSuccess }, answer)
		);
		await notes();
		await fireEvent.click(screen.getAllByRole('button').at(-1)!);
		await fireEvent.keyDown(window, { code: 'Escape' });
		expect(get(store)).toHaveLength(0);
		const other = dialog({ initialNotes: 'other' });
		if (anotherIsOpen) store.trigger(other);

		saved.resolve();
		await waitFor(() => expect(onSuccess).toHaveBeenCalledOnce());
		expect(get(store)).toEqual(anotherIsOpen ? [other] : []);
		expect(other.response).not.toHaveBeenCalled();
		expect(answer.mock.calls).toEqual([[undefined]]);
	}
);

it('opens a dialog after a wait only if it is still wanted', () => {
	const store = modalService();
	const [first, second, late] = [dialog(), dialog(), dialog()];
	const openFirst = store.triggerLater();
	const openSecond = store.triggerLater();
	openFirst(first);
	openSecond(second);
	expect(get(store)).toEqual([second]);
	expect(first.response).toHaveBeenCalledExactlyOnceWith(undefined);

	const openLate = store.triggerLater();
	window.history.pushState({}, '', '/elsewhere');
	openLate(late);
	expect(get(store)).toEqual([second]);
	expect(late.response).toHaveBeenCalledExactlyOnceWith(undefined);

	const overtaken = dialog();
	const openOvertaken = store.triggerLater();
	store.trigger(first);
	openOvertaken(overtaken);
	expect(get(store)).toEqual([second, first]);
	expect(overtaken.response).toHaveBeenCalledExactlyOnceWith(undefined);
});

it('closes the open dialog when the user leaves the page, and keeps it on the same path', async () => {
	const store = setup();
	const response = vi.fn();
	store.trigger(dialog({}, response));
	await notes();
	const navigate = vi.mocked(onNavigate).mock.lastCall![0] as (navigation: unknown) => void;
	const at = (path: string) => ({ url: new URL(path, 'http://localhost') });

	navigate({ from: at('/perimeters'), to: at('/perimeters?page=2') });
	expect(get(store)).toHaveLength(1);

	navigate({ from: at('/perimeters'), to: at('/notifications') });
	expect(get(store)).toHaveLength(0);
	expect(response).toHaveBeenCalledWith(undefined);
});
