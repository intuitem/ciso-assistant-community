import { flushSync, mount, unmount } from 'svelte';
import { get, writable } from 'svelte/store';
import { afterEach, expect, it, vi } from 'vitest';

// The generated translations are tens of MB: loading them here for a few
// labels makes the coverage run exhaust the heap. Every message echoes its key.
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
// The pickers have tests of their own.
vi.mock('./ValidationStageEditor.svelte', () => ({ default: () => {} }));

import ValidationStagesField from './ValidationStagesField.svelte';

const stage = (user: string) => ({ name: '', mode: 'any', approvers: [{ user, team: null }] });
const setup = (data: object, props = {}) => {
	const form = { form: writable<any>(data), errors: writable({}) };
	const field = mount(ValidationStagesField, {
		target: document.body,
		props: { form, ...props } as any
	});
	flushSync();
	return { data: form.form, field };
};

afterEach(() => {
	vi.unstubAllGlobals();
	vi.useRealTimers();
});

it('takes back the stages of a form that was closed', async () => {
	const stages = [stage('ann'), { ...stage('bob'), name: 'Legal' }];
	const { data, field } = setup({}, { cacheLock: { promise: Promise.resolve(stages) } });
	expect(get(data).stages).toHaveLength(1);
	await vi.waitFor(() => expect(get(data).stages).toEqual(stages));
	flushSync();
	expect(document.querySelectorAll('[data-testid="validation-stage"]')).toHaveLength(2);
	await unmount(field);
});

it('drops the warning about an approver who was replaced', async () => {
	vi.useFakeTimers();
	const answer = vi.fn(async () => Response.json({ without_access: ['ann'] }));
	vi.stubGlobal('fetch', answer);
	const { data, field } = setup({ stages: [stage('ann')], assets: ['asset'] });
	await vi.advanceTimersByTimeAsync(300);
	flushSync();
	expect(document.querySelector('[role="status"]')?.textContent).toContain('ann');

	answer.mockRejectedValue(new TypeError('offline'));
	data.update((value) => ({ ...value, stages: [stage('bob')] }));
	flushSync();
	await vi.advanceTimersByTimeAsync(300);
	flushSync();
	expect(answer).toHaveBeenCalledTimes(2);
	expect(document.querySelector('[role="status"]')).toBeNull();
	await unmount(field);
});
