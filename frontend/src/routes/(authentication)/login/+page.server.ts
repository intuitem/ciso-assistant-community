import { getSecureRedirect } from '#lib/utils/helpers.js';

import { ALLAUTH_API_URL, BASE_API_URL } from '#lib/utils/constants.js';
import { logger } from '#lib/server/logger.js';
import { safeTranslate } from '#lib/utils/i18n.js';
import { loginSchema } from '#lib/utils/schemas.js';
import type { LoginRequestBody } from '#lib/utils/types.js';
import { fail, redirect, type Actions } from '@sveltejs/kit';
import { setError, superValidate } from 'sveltekit-superforms';
import { zod4 as zod } from 'sveltekit-superforms/adapters';
import type { PageServerLoad } from './$types';
import { mfaAuthenticateSchema } from './mfa/utils/schemas';
import { m } from '#paraglide/messages.js';

interface AuthenticationFlow {
	id:
		| 'verify_email'
		| 'login'
		| 'signup'
		| 'provider_redirect'
		| 'provider_signup'
		| 'provider_token'
		| 'mfa_authenticate'
		| 'reauthenticate'
		| 'mfa_reauthenticate';
	provider?: Record<string, string>;
	is_pending: boolean;
	types: ('totp' | 'recovery_codes' | 'webauthn')[];
}

export const load: PageServerLoad = async ({ fetch, request, locals, url, cookies }) => {
	// redirect user if already logged in
	const user = await locals.getUser();
	if (user) {
		const next = getSecureRedirect(url.searchParams.get('next'));
		redirect(302, next || (user.is_auditee ? '/auditee-dashboard' : '/analytics'));
	}

	// Whatever the way in (password, MFA, SSO), the next session may show the welcome window again.
	cookies.delete('show_first_login_modal', { path: '/' });

	const form = await superValidate(request, zod(loginSchema));

	const SSOInfo = await fetch(`${BASE_API_URL}/settings/sso/info/`).then((res) => res.json());

	const mfaAuthenticateForm = await superValidate(request, zod(mfaAuthenticateSchema));

	return { form, SSOInfo, mfaAuthenticateForm };
};

export const actions: Actions = {
	login: async ({ request, fetch, cookies, url }) => {
		const form = await superValidate(request, zod(loginSchema));
		if (!form.valid) {
			return fail(400, { form });
		}

		const email = form.data.username;
		const password = form.data.password;

		const login: LoginRequestBody = {
			email,
			password
		};

		const endpoint = `${ALLAUTH_API_URL}/auth/login`;

		const requestInitOptions: RequestInit = {
			method: 'POST',
			body: JSON.stringify(login)
		};

		const res = await fetch(endpoint, requestInitOptions).then((res) => res.json());

		if (res.status !== 200) {
			logger.warning('Login failed', { status: res.status });
			if (res.errors) {
				res.errors.forEach((error) => {
					// non-field errors (e.g. too_many_login_attempts) have no param
					if (error.param) {
						setError(form, error.param, safeTranslate(error.code));
					} else {
						setError(form, safeTranslate(error.code));
					}
				});
				return fail(res.status, { form });
			}
			// allauth's per-IP "login" rate limit answers a bare {"status": 429}
			if (res.status === 429) {
				return setError(form, m.tooManyLoginAttempts(), { status: 429 });
			}
			if (res.status === 401 && res.data) {
				// User is not authenticated
				const flows: AuthenticationFlow[] = res.data.flows;
				if (flows.length > 0) {
					const mfaFlow = flows.find((flow) => flow.id === 'mfa_authenticate');
					const sessionToken = res.meta.session_token;
					if (sessionToken) {
						cookies.set('allauth_session_token', sessionToken, {
							httpOnly: true,
							sameSite: 'lax',
							path: '/',
							secure: true
						});
					}

					if (mfaFlow) {
						return {
							form,
							mfa: true,
							mfaFlow
						};
					}
				}
			}
			return { form };
		}

		cookies.set('token', res.meta.access_token, {
			httpOnly: true,
			sameSite: 'lax',
			path: '/',
			secure: true
		});

		cookies.set('allauth_session_token', res.meta.session_token, {
			httpOnly: true,
			sameSite: 'lax',
			path: '/',
			secure: true
		});

		cookies.set('show_first_login_modal', 'true', {
			httpOnly: false,
			sameSite: 'lax',
			path: '/',
			secure: true
		});
		const next = url.searchParams.get('next');
		const secureNext = getSecureRedirect(next) || '/';
		redirect(302, secureNext);
	},
	mfaAuthenticate: async (event) => {
		const formData = await event.request.formData();
		if (!formData) return fail(400, { error: 'No form data' });

		const form = await superValidate(formData, zod(mfaAuthenticateSchema));
		if (!form.valid) return fail(400, { form });

		const endpoint = `${ALLAUTH_API_URL}/auth/2fa/authenticate`;
		const requestInitOptions: RequestInit = {
			method: 'POST',
			body: JSON.stringify(form.data)
		};

		const response = await event.fetch(endpoint, requestInitOptions).then((res) => res.json());

		if (response.status !== 200) {
			logger.warning('Could not authenticate using TOTP', { status: response.status });
			if (Object.hasOwn(response, 'errors')) {
				response.errors.forEach((error) => {
					setError(form, error.param, error.code);
				});
			}
			return fail(response.status, { form });
		}

		event.cookies.set('token', response.meta.access_token, {
			httpOnly: true,
			sameSite: 'lax',
			path: '/',
			secure: true
		});

		event.cookies.set('allauth_session_token', response.meta.session_token, {
			httpOnly: true,
			sameSite: 'lax',
			path: '/',
			secure: true
		});

		return { form };
	},
	mfaAuthenticateWebAuthn: async (event) => {
		const formData = await event.request.formData();
		if (!formData) return fail(400, { error: 'No form data' });

		const credentialJson = formData.get('credential');
		if (!credentialJson || typeof credentialJson !== 'string') {
			return fail(400, { error: 'Missing credential' });
		}

		let credential;
		try {
			credential = JSON.parse(credentialJson);
		} catch {
			return fail(400, { error: 'Invalid credential' });
		}

		const endpoint = `${ALLAUTH_API_URL}/auth/webauthn/authenticate`;
		const requestInitOptions: RequestInit = {
			method: 'POST',
			body: JSON.stringify({ credential })
		};

		let response;
		try {
			const res = await event.fetch(endpoint, requestInitOptions);
			response = await res.json();
		} catch {
			return fail(502, { error: 'WebAuthn authentication failed' });
		}

		if (response.status !== 200) {
			logger.warning('Could not authenticate using WebAuthn', { status: response.status });
			return fail(response.status, { error: 'WebAuthn authentication failed' });
		}

		event.cookies.set('token', response.meta.access_token, {
			httpOnly: true,
			sameSite: 'lax',
			path: '/',
			secure: true
		});

		event.cookies.set('allauth_session_token', response.meta.session_token, {
			httpOnly: true,
			sameSite: 'lax',
			path: '/',
			secure: true
		});

		const next = event.url.searchParams.get('next');
		const secureNext = getSecureRedirect(next) || '/';
		redirect(302, secureNext);
	}
};
