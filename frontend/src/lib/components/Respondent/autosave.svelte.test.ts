import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Autosave, type Outcome } from './autosave.svelte.js';

const answer = (value: unknown, extra = {}) => ({
	id: 'ra',
	field: 'answers',
	urn: 'q1',
	value,
	...extra
});

describe('Autosave', () => {
	const send = vi.fn<(id: string, patch: Record<string, unknown>) => Promise<Outcome>>();
	const settled = vi.fn();
	let autosave: Autosave;

	beforeEach(() => {
		vi.useFakeTimers();
		send.mockReset().mockResolvedValue('saved');
		settled.mockReset();
		autosave = new Autosave(send, settled);
	});
	afterEach(() => {
		autosave.stop();
		vi.useRealTimers();
	});

	it('sends only the changed answer', async () => {
		autosave.save(answer('a'));
		await autosave.flush();
		expect(send).toHaveBeenCalledExactlyOnceWith('ra', { answers: { q1: 'a' } });
		expect(autosave.unsaved).toBe(false);
		expect(autosave.savedAt).not.toBeNull();
	});

	it('sends a value changed while the previous one was in flight', async () => {
		let release = (_: Outcome) => {};
		send.mockReturnValueOnce(new Promise((resolve) => (release = resolve)));
		autosave.save(answer('a'));
		const done = autosave.flush();
		await Promise.resolve();
		autosave.save(answer('b'));
		expect(send).toHaveBeenCalledTimes(1);
		release('saved');
		await done;
		expect(send).toHaveBeenLastCalledWith('ra', { answers: { q1: 'b' } });
		expect(autosave.unsaved).toBe(false);
	});

	it('keeps everything during an outage and retries on its own', async () => {
		send.mockResolvedValueOnce('network');
		autosave.save(answer('a'));
		autosave.save({ id: 'ra', field: 'observation', value: 'note', keep: true });
		await autosave.flush();
		expect(autosave.failed).toHaveLength(2);
		expect(settled).not.toHaveBeenCalled();

		await vi.advanceTimersByTimeAsync(10_000);
		expect(autosave.unsaved).toBe(false);
		expect(send).toHaveBeenLastCalledWith('ra', { observation: 'note' });
	});

	it('drops a refused choice and reports it', async () => {
		send.mockResolvedValue('refused');
		autosave.save(answer('a'));
		await autosave.flush();
		expect(autosave.unsaved).toBe(false);
		expect(settled.mock.calls[0][0]).toMatchObject([{ urn: 'q1' }]);
	});

	it('keeps refused text, without resending it until asked', async () => {
		send.mockResolvedValueOnce('refused');
		autosave.save(answer('long text', { keep: true }));
		await autosave.flush();
		expect(autosave.failed).toMatchObject([{ value: 'long text', error: 'refused' }]);

		await autosave.flush();
		expect(send).toHaveBeenCalledTimes(1);
		await autosave.retry();
		expect(autosave.unsaved).toBe(false);
	});

	it('forgets a refusal once a later edit of the same answer is saved', async () => {
		let release = (_: Outcome) => {};
		send
			.mockResolvedValueOnce('refused')
			.mockReturnValueOnce(new Promise((resolve) => (release = resolve)));
		autosave.save(answer('a'));
		autosave.save(answer('x', { urn: 'q2' }));
		const done = autosave.flush();
		while (send.mock.calls.length < 2) await Promise.resolve();
		autosave.save(answer('b'));
		release('saved');
		await done;
		expect(send).toHaveBeenLastCalledWith('ra', { answers: { q1: 'b' } });
		expect(settled).toHaveBeenCalledExactlyOnceWith([]);
	});

	it('waits for the reload after a save before the flush ends', async () => {
		let reloaded = false;
		settled.mockImplementation(async () => {
			await Promise.resolve();
			reloaded = true;
		});
		autosave.save(answer('a'));
		await autosave.flush();
		expect(reloaded).toBe(true);
	});

	it('keeps retrying after a slow reload', async () => {
		settled.mockImplementation(() => new Promise((resolve) => setTimeout(resolve, 15_000)));
		send.mockResolvedValueOnce('saved').mockResolvedValueOnce('network');
		autosave.save(answer('a'));
		autosave.save(answer('b', { urn: 'q2' }));
		autosave.flush();
		await vi.advanceTimersByTimeAsync(15_000);
		await vi.advanceTimersByTimeAsync(10_000);
		expect(send).toHaveBeenCalledTimes(3);
	});

	it('stops retrying once the page is left', async () => {
		send.mockResolvedValue('network');
		autosave.save(answer('a'));
		const flushing = autosave.flush();
		autosave.stop();
		await flushing;
		await vi.advanceTimersByTimeAsync(30_000);
		expect(send).toHaveBeenCalledTimes(1);
	});

	it('waits for an edit made during the reload', async () => {
		let reloaded = () => {};
		settled.mockReturnValueOnce(new Promise<void>((resolve) => (reloaded = resolve)));
		autosave.save(answer('a'));
		const done = autosave.flush();
		while (!settled.mock.calls.length) await Promise.resolve();
		autosave.save(answer('b', { urn: 'q2' }));
		reloaded();
		await done;
		expect(send).toHaveBeenLastCalledWith('ra', { answers: { q2: 'b' } });
		expect(autosave.unsaved).toBe(false);
	});

	it('sends a delayed change once, with its last value', async () => {
		autosave.save({ id: 'ra', field: 'score', value: 1 }, 500);
		autosave.save({ id: 'ra', field: 'score', value: 3 }, 500);
		expect(autosave.unsaved).toBe(true);
		await vi.advanceTimersByTimeAsync(500);
		expect(send).toHaveBeenCalledExactlyOnceWith('ra', { score: 3 });
	});
});
