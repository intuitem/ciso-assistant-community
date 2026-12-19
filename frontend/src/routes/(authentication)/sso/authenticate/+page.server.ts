import { BASE_API_URL } from '#lib/utils/constants.js';
import { logger } from '#lib/server/logger.js';
import { getSecureRedirect } from '#lib/utils/helpers.js';
import { redirect } from '@sveltejs/kit';
import { setFlash } from 'sveltekit-flash-message/server';
import { m } from '#paraglide/messages.js';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ fetch, locals, cookies, url }) => {
	const user = await locals.getUser();
	if (user) {
		redirect(302, user.is_auditee ? '/auditee-dashboard' : '/analytics');
	}

	const token = cookies.get('token');
	if (!token) {
		redirect(302, '/login');
	}

	// User is logged in, now we need to fetch allauth's session token
	// to end the authentication flow
	const allauthSessionEndpoint = `${BASE_API_URL}/iam/session-token/`;
	const ssoSessionKey = cookies.get('sessionid');
	const allauthSessionResponse = await fetch(allauthSessionEndpoint, {
		method: 'POST',
		headers: ssoSessionKey ? { 'X-SSO-Session-Key': ssoSessionKey } : {}
	});

	if (!allauthSessionResponse.ok) {
		logger.error('Failed to fetch allauth session token', {
			status: allauthSessionResponse.status
		});
		redirect(302, '/login');
	}

	const allauthSessionToken = await allauthSessionResponse.json().then((res) => res.token);

	if (!allauthSessionToken || typeof allauthSessionToken !== 'string') {
		logger.error('Session token response missing or invalid token field');
		redirect(302, '/login');
	}

	// The destination runs this same check and sends a refused session back to the
	// login page with `next`, which the automatic SSO redirect would turn into a
	// loop. A refusal here is a failed sign-in: stop on the form instead.
	// A request that fails outright counts as a refusal too, not as an error page.
	const currentUserResponse = await fetch(`${BASE_API_URL}/iam/current-user/`).catch(() => null);
	if (!currentUserResponse?.ok) {
		logger.error('Session refused after SSO sign-in', { status: currentUserResponse?.status });
		cookies.delete('token', { path: '/' });
		setFlash({ type: 'error', message: m.failedSSO() }, cookies);
		redirect(302, '/login');
	}

	cookies.set('allauth_session_token', allauthSessionToken, {
		httpOnly: true,
		sameSite: 'lax',
		path: '/',
		secure: true
	});

	const next = getSecureRedirect(url.searchParams.get('next')) || '/';
	redirect(302, next);
};
