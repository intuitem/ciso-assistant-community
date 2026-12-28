import { describe, it, expect } from 'vitest';

import { resolveSupportedLocale } from './locales';

describe('resolveSupportedLocale', () => {
	const supported = ['en', 'fr', 'de'];

	it('keeps the UI locale when the picker offers it', () => {
		expect(resolveSupportedLocale('fr', supported)).toBe('fr');
	});

	it('falls back to English when the UI locale is not listed', () => {
		expect(resolveSupportedLocale('hi', supported)).toBe('en');
	});

	it('uses the provided fallback when given', () => {
		expect(resolveSupportedLocale('ur', supported, 'fr')).toBe('fr');
	});
});
