import { afterEach, describe, expect, it, vi } from 'vitest';
import { isBelowLg, isBelowMd } from './viewport';

/** Answers `(width < Nrem)` for a window of the given width and font size. */
function stubWindow(width: number, fontSize = 16) {
	const listeners = new Map<string, Set<(e: { matches: boolean }) => void>>();
	const matchesNow = (query: string) =>
		width < Number(/width < ([\d.]+)rem/.exec(query)?.[1]) * fontSize;
	vi.stubGlobal('matchMedia', (query: string) => {
		const own = listeners.get(query) ?? new Set();
		listeners.set(query, own);
		return {
			matches: matchesNow(query),
			addEventListener: (_: string, fn: (e: { matches: boolean }) => void) => own.add(fn),
			removeEventListener: (_: string, fn: (e: { matches: boolean }) => void) => own.delete(fn)
		};
	});
	return {
		resize(to: number) {
			width = to;
			for (const [query, own] of listeners)
				for (const fn of own) fn({ matches: matchesNow(query) });
		},
		listening: () => [...listeners.values()].reduce((sum, own) => sum + own.size, 0)
	};
}

function read(store: typeof isBelowMd): boolean {
	let value = false;
	store.subscribe((v) => (value = v))();
	return value;
}

afterEach(() => vi.unstubAllGlobals());

describe('viewport', () => {
	it.each([
		[767, true, true],
		[768, false, true],
		[1023, false, true],
		[1024, false, false]
	])('at %i px: below md %s, below lg %s', (width, md, lg) => {
		stubWindow(width);
		expect(read(isBelowMd)).toBe(md);
		expect(read(isBelowLg)).toBe(lg);
	});

	it('switches later with a larger font size, like the style sheet', () => {
		stubWindow(900, 20);
		expect(read(isBelowMd)).toBe(true);
	});

	it('follows the window until nobody listens', () => {
		const win = stubWindow(1280);
		const seen: boolean[] = [];
		const stop = isBelowMd.subscribe((v) => seen.push(v));
		win.resize(390);
		win.resize(1280);
		expect(seen).toEqual([false, true, false]);
		stop();
		expect(win.listening()).toBe(0);
	});
});
