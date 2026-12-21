import { describe, expect, it } from 'vitest';
import { m } from '#paraglide/messages.js';
import { failureMessage } from './portalActions';

describe('failureMessage', () => {
	it('reads flat, list and nested DRF error bodies', () => {
		expect(failureMessage('{"detail":"denied"}')).toBe('denied');
		expect(failureMessage('{"name":["required"]}')).toBe('required');
		expect(failureMessage('{"branding":{"logo_url":["must be an http(s) URL"]}}')).toBe(
			'must be an http(s) URL'
		);
	});

	it('falls back when there is no message', () => {
		expect(failureMessage('not json')).toBe(m.error());
		expect(failureMessage('{"x":[""]}')).toBe(m.error());
		expect(failureMessage(undefined)).toBe(m.error());
	});
});
