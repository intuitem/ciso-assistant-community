import { beforeEach, describe, expect, it } from 'vitest';

import { page } from '$app/state';
import { formatDate, sampleDateForPreference } from './datetime';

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

	it('puts the month first with its unit when asked', () => {
		page.data = { user: { preferences: { date_format: 'long_mdy' } } };
		expect(formatDate(date, false, 'zh')).toBe('12月5日, 2026');
		expect(formatDate(date, false, 'en')).toBe('December 5, 2026');
		expect(sampleDateForPreference('long_mdy', 'zh')).toBe('5月31日, 2026');
		expect(sampleDateForPreference('long_dmy', 'zh')).toBe('2026年5月31日');
	});
});
