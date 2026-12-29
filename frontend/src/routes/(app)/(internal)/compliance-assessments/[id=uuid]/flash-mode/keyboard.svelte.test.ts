import { fireEvent, render, waitFor } from '@testing-library/svelte';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import FlashMode from './+page.svelte';

vi.hoisted(() => {
	window.matchMedia ??= (() => ({
		matches: false,
		addEventListener: () => {},
		removeEventListener: () => {}
	})) as unknown as typeof window.matchMedia;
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
vi.mock('$app/state', () => ({ page: { data: { user: {}, settings: {} } } }));
vi.mock('#lib/components/Toast/stores.js', () => ({ getToastStore: () => ({ trigger: vi.fn() }) }));
vi.mock('#lib/utils/access-control.js', () => ({ canPerformActionOnObject: () => true }));

const requirement = (n: number) => ({ id: `req-${n}`, order_id: n, name: `Requirement ${n}` });
const requirementAssessment = (n: number, result: string) => ({
	id: `ra-${n}`,
	requirement: requirement(n),
	name: `Requirement ${n}`,
	result
});

describe('keyboard in flash mode', () => {
	let answerSave: (() => void)[];

	beforeEach(() => {
		answerSave = [];
		vi.stubGlobal(
			'fetch',
			vi.fn(
				() =>
					new Promise<Response>((resolve) =>
						answerSave.push(() =>
							resolve(
								new Response(
									JSON.stringify({ type: 'success', status: 200, data: { status: 200, body: {} } })
								)
							)
						)
					)
			)
		);
		render(FlashMode, {
			props: {
				data: {
					compliance_assessment: { id: 'ca', status: 'in_progress' },
					requirements: [requirement(1), requirement(2)],
					requirement_assessments: [
						requirementAssessment(1, 'compliant'),
						requirementAssessment(2, 'not_assessed')
					],
					submittedIds: []
				}
			} as any
		});
	});

	const radio = (id: string) => document.getElementById(id) as HTMLInputElement;
	const position = () => document.querySelector('.counter-current')?.textContent;

	it('moves the focus to the result of the next requirement', async () => {
		radio('compliant').focus();
		await fireEvent.keyDown(radio('compliant'), { key: 'n' });
		expect(position()).toBe('2');
		await waitFor(() => expect(document.activeElement).toBe(radio('not_assessed')));
	});

	it('leaves browser shortcuts alone', async () => {
		expect(await fireEvent.keyDown(document.body, { key: 'l', ctrlKey: true })).toBe(true);
		expect(position()).toBe('1');
	});

	it('saves results one at a time, in order', async () => {
		await fireEvent.click(radio('non_compliant'));
		await fireEvent.click(radio('not_applicable'));
		await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
		answerSave[0]();
		await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
		const saved = vi.mocked(fetch).mock.calls.map(([, init]) => JSON.parse(init!.body as string));
		expect(saved.map(({ result }) => result)).toEqual(['non_compliant', 'not_applicable']);
	});
});
