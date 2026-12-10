import { beforeEach, describe, expect, it } from 'vitest';

import { page } from '$app/state';
import { formatDate } from './datetime';

const date = new Date(2026, 11, 5);

describe('formatDate with a long date preference', () => {
	beforeEach(() => {
		page.data = { user: { preferences: { date_format: 'long_dmy' } } };
	});

	it('orders day, month and year', () => {
		expect(formatDate(date, false, 'fr')).toBe('5 décembre 2026');
	});

	it('keeps the date units of a numeric month', () => {
		expect(formatDate(date, false, 'zh')).toBe('2026年12月5日');
	});
});
