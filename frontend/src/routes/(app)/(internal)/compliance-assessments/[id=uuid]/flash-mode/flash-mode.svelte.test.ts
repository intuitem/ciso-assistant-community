import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import FlashMode from './+page.svelte';

const trigger = vi.hoisted(() => {
	window.matchMedia ??= (() => ({
		matches: false,
		addEventListener: () => {},
		removeEventListener: () => {}
	})) as unknown as typeof window.matchMedia;
	return vi.fn();
});

// The generated translations are tens of MB: every message echoes its key instead.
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
vi.mock('#lib/components/Toast/stores.js', () => ({ getToastStore: () => ({ trigger }) }));
vi.mock('#lib/components/MarkdownRenderer.svelte', () => ({ default: () => {} }));
vi.mock('#lib/utils/access-control.js', () => ({ canPerformActionOnObject: () => true }));

const YES = 'urn:choice:yes';

function renderPage() {
	return render(FlashMode, {
		props: {
			data: {
				compliance_assessment: { id: 'ca', name: 'Audit', status: 'in_progress' },
				requirements: [
					{
						id: 'req',
						urn: 'urn:req',
						questions: {
							'urn:choice': {
								type: 'unique_choice',
								text: 'Is it done?',
								choices: [
									{ urn: YES, value: 'Done' },
									{ urn: 'urn:choice:no', value: 'Not done' }
								]
							},
							'urn:text': { type: 'text', text: 'How?' }
						}
					}
				],
				requirement_assessments: [
					{
						id: 'ra',
						name: 'Access rights',
						requirement: { id: 'req' },
						assessable: true,
						result: 'non_compliant',
						observation: '',
						answers: {}
					}
				],
				submittedIds: []
			}
		} as any
	});
}

// The action answers 200 with the status of the backend inside.
function stubSave(status: number, body: Record<string, unknown> = {}) {
	const action = { type: 'success', status: 200, data: { status, body } };
	const fetchMock = vi.fn(async (..._: unknown[]) => new Response(JSON.stringify(action)));
	vi.stubGlobal('fetch', fetchMock);
	return fetchMock;
}

// The replies arrive when, and in the order in which, the test sends them.
function holdSaves() {
	const replies: ((status: number, body?: Record<string, unknown>) => Promise<void>)[] = [];
	vi.stubGlobal('fetch', () => {
		return new Promise((resolve) =>
			replies.push(async (status, body = {}) => {
				const action = { type: 'success', status: 200, data: { status, body } };
				resolve(new Response(JSON.stringify(action)));
				await new Promise((settled) => setTimeout(settled));
			})
		);
	});
	return replies;
}

const radio = (container: Element, value: string) =>
	container.querySelector<HTMLInputElement>(`input[type=radio][value=${value}]`)!;

describe('flash mode', () => {
	beforeEach(() => trigger.mockReset());
	afterEach(() => vi.unstubAllGlobals());

	it('keeps a result that was saved', async () => {
		const fetchMock = stubSave(200, { result: 'compliant' });
		const { container } = renderPage();
		await fireEvent.click(radio(container, 'compliant'));
		await waitFor(() => expect(fetchMock).toHaveBeenCalled());
		expect(JSON.parse((fetchMock.mock.calls[0][1] as RequestInit).body as string)).toEqual({
			id: 'ra',
			result: 'compliant'
		});
		await new Promise((resolve) => setTimeout(resolve));
		expect(radio(container, 'compliant').checked).toBe(true);
		expect(trigger).not.toHaveBeenCalled();
	});

	it('shows the stored result again and says so when a result is not saved', async () => {
		stubSave(400);
		const { container } = renderPage();
		await fireEvent.click(radio(container, 'compliant'));
		await waitFor(() =>
			expect(trigger).toHaveBeenCalledWith(expect.objectContaining({ message: 'notSaved' }))
		);
		await waitFor(() => expect(radio(container, 'non_compliant').checked).toBe(true));
	});

	it('does the same when the server cannot be reached', async () => {
		vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
		vi.spyOn(console, 'error').mockImplementation(() => {});
		const { container } = renderPage();
		await fireEvent.click(radio(container, 'compliant'));
		await waitFor(() => expect(trigger).toHaveBeenCalledOnce());
		await waitFor(() => expect(radio(container, 'non_compliant').checked).toBe(true));
	});

	it('goes back to the stored result when two choices in a row are not saved', async () => {
		const replies = holdSaves();
		const { container } = renderPage();
		await fireEvent.click(radio(container, 'compliant'));
		await fireEvent.click(radio(container, 'partially_compliant'));
		await replies[0](400);
		expect(radio(container, 'partially_compliant').checked).toBe(true);
		await replies[1](400);
		expect(radio(container, 'non_compliant').checked).toBe(true);
	});

	it('goes back to an earlier choice that was saved', async () => {
		const replies = holdSaves();
		const { container } = renderPage();
		await fireEvent.click(radio(container, 'compliant'));
		await fireEvent.click(radio(container, 'partially_compliant'));
		await replies[1](400);
		await replies[0](200, { result: 'compliant' });
		expect(radio(container, 'compliant').checked).toBe(true);
	});

	it('keeps the last choice when the replies arrive in another order', async () => {
		const replies = holdSaves();
		const { container } = renderPage();
		await fireEvent.click(radio(container, 'compliant'));
		await fireEvent.click(radio(container, 'partially_compliant'));
		await replies[1](200, { result: 'partially_compliant' });
		await replies[0](200, { result: 'compliant' });
		expect(radio(container, 'partially_compliant').checked).toBe(true);
	});

	it('takes back two answers in a row that are not saved', async () => {
		const replies = holdSaves();
		renderPage();
		const choices = ['Done', 'Not done'].map((name) => screen.getByRole('button', { name }));
		await fireEvent.click(choices[0]);
		await fireEvent.click(choices[1]);
		expect(choices[1].className).toContain('preset-filled');
		await replies[0](500);
		await replies[1](500);
		for (const choice of choices) expect(choice.className).not.toContain('preset-filled');
	});

	it('takes back a chosen answer that is not saved', async () => {
		stubSave(500);
		renderPage();
		const choice = screen.getByRole('button', { name: 'Done' });
		await fireEvent.click(choice);
		await waitFor(() => expect(trigger).toHaveBeenCalledOnce());
		await waitFor(() => expect(choice.className).not.toContain('preset-filled'));
	});

	it('keeps typed text that is not saved', async () => {
		stubSave(500);
		renderPage();
		const field = screen.getByPlaceholderText<HTMLTextAreaElement>('observation...');
		await fireEvent.input(field, { target: { value: 'Seen on site' } });
		await waitFor(
			() =>
				expect(trigger).toHaveBeenCalledWith(expect.objectContaining({ message: 'textRefused' })),
			{ timeout: 2000 }
		);
		expect(field.value).toBe('Seen on site');
	});

	it('shows the result that the server computed from an answer', async () => {
		stubSave(200, { result: 'partially_compliant' });
		const { container } = renderPage();
		await fireEvent.click(screen.getByRole('button', { name: 'Done' }));
		await waitFor(() => expect(radio(container, 'partially_compliant').checked).toBe(true));
	});
});
