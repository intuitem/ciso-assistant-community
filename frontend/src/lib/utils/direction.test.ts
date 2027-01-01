import { afterEach, describe, expect, it, vi } from 'vitest';
import { isRtl, logicalKey } from './direction';

const locale = vi.hoisted(() => ({ dir: 'ltr' }));
vi.mock('#paraglide/runtime.js', async (original) => ({
	...(await original<object>()),
	getTextDirection: () => locale.dir
}));

describe('direction', () => {
	afterEach(() => (locale.dir = 'ltr'));

	it('leaves the arrows alone in LTR', () => {
		expect(isRtl()).toBe(false);
		expect(logicalKey('ArrowLeft')).toBe('ArrowLeft');
	});

	it('swaps only the horizontal arrows in RTL', () => {
		locale.dir = 'rtl';
		expect(['ArrowLeft', 'ArrowRight', 'ArrowUp', 'Enter'].map(logicalKey)).toEqual([
			'ArrowRight',
			'ArrowLeft',
			'ArrowUp',
			'Enter'
		]);
	});
});
