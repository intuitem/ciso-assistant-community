import { describe, expect, it } from 'vitest';
import { shouldRedirectToSSO } from './auto-sso';

const url = (path: string) => new URL(path, 'https://ciso.example.com');
const AUTO = { is_enabled: true, auto_login: true };
const MANUAL = { is_enabled: true, auto_login: false };

describe('shouldRedirectToSSO', () => {
	it('never redirects when SSO is disabled', () => {
		const disabled = { is_enabled: false, auto_login: true };
		expect(shouldRedirectToSSO(url('/login?sso'), disabled)).toBe(false);
		expect(shouldRedirectToSSO(url('/login?next=/analytics'), disabled)).toBe(false);
		expect(shouldRedirectToSSO(url('/login?sso'), null)).toBe(false);
	});

	it('redirects on ?sso whatever the setting', () => {
		expect(shouldRedirectToSSO(url('/login?sso'), MANUAL)).toBe(true);
		expect(shouldRedirectToSSO(url('/login?sso&next=/analytics'), MANUAL)).toBe(true);
	});

	it('without the setting, a visit carrying next shows the form', () => {
		expect(shouldRedirectToSSO(url('/login?next=/analytics'), MANUAL)).toBe(false);
	});

	it('with the setting, a visit carrying next redirects', () => {
		expect(shouldRedirectToSSO(url('/login?next=/'), AUTO)).toBe(true);
		expect(shouldRedirectToSSO(url('/login?next=%2Fanalytics'), AUTO)).toBe(true);
	});

	it('with the setting, plain /login still shows the form', () => {
		// where logout, SSO errors and the password flows land
		expect(shouldRedirectToSSO(url('/login'), AUTO)).toBe(false);
	});

	it('with the setting, a form action URL shows the form', () => {
		expect(shouldRedirectToSSO(url('/login?/login&next=%2F'), AUTO)).toBe(false);
		expect(shouldRedirectToSSO(url('/login?/mfaAuthenticate&next=%2F'), AUTO)).toBe(false);
	});
});
