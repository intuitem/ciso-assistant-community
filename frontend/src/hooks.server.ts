import { error, isRedirect, redirect, type RequestEvent } from '@sveltejs/kit';
import { BASE_API_URL, DEFAULT_LANGUAGE } from '#lib/utils/constants.js';
import { safeTranslate, setUseRiskCategoryLabel } from '#lib/utils/i18n.js';
import { bufferJsonResponse } from '#lib/utils/responses.js';
import type { User } from '#lib/utils/types.js';
import { setFlash } from 'sveltekit-flash-message/server';

import { loadFeatureFlags } from '#lib/feature-flags.js';
import { logger, installJsonConsole } from '#lib/server/logger.js';
import { paraglideMiddleware } from '#paraglide/server.js';

import {
	sequence,
	type Handle,
	type HandleFetch,
	type HandleServerError
} from '@sveltejs/kit/hooks';

import {
	defineCustomServerStrategy,
	extractLocaleFromHeader,
	getTextDirection,
	toLocale
} from '#paraglide/runtime.js';

// Runs once at server start. When LOG_FORMAT=json, routes the whole SSR stdout
// stream (including not-yet-migrated console.* call sites) through JSON output.
installJsonConsole();

const fallbackLocaleStore = new WeakMap<Request, string>();

defineCustomServerStrategy('custom-fallback', {
	getLocale: (request) => (request && fallbackLocaleStore.get(request)) ?? DEFAULT_LANGUAGE
});

const RETRYABLE_STATUSES = new Set([429, 502, 503, 504]);

function memoize<T>(fn: () => Promise<T>): () => Promise<T> {
	let pending: Promise<T> | undefined;
	return () => (pending ??= fn());
}

async function fetchWithRetry(
	url: string,
	init?: RequestInit,
	retries = 3,
	delay = 2000
): Promise<Response> {
	for (let attempt = 0; attempt < retries; attempt++) {
		try {
			const response = await fetch(url, { ...init, signal: AbortSignal.timeout(1000) });
			if (response.ok || !RETRYABLE_STATUSES.has(response.status) || attempt === retries - 1) {
				return response;
			}
		} catch (error) {
			if (attempt === retries - 1) throw error;
		}
		await new Promise((r) => setTimeout(r, delay * (attempt + 1)));
	}
	throw new Error('unreachable');
}

async function fetchDefaultLanguage(): Promise<string> {
	try {
		const response = await fetchWithRetry(`${BASE_API_URL}/settings/general/default-language/`, {
			headers: { 'content-type': 'application/json' }
		});
		if (response.ok) {
			const data = await response.json();
			const language = data?.default_language;
			if (typeof language === 'string' && language.length > 0) return language;
		}
	} catch (error) {
		logger.error('Unable to fetch default language', { error });
	}
	return DEFAULT_LANGUAGE;
}

// shortcut: the languages with every trust center text, others would mix with English.
// Add one here once its messages file is complete.
const TRUST_LOCALES = ['en', 'fr', 'hu'];

async function ensureDefaultLocale(event: RequestEvent): Promise<string> {
	const existingLocale = event.cookies.get('CISO_LOCALE');
	if (existingLocale) return existingLocale;

	// Trust center visitors have no account, hence no preference but their browser's.
	const visitorLocale = event.route.id?.startsWith('/trust')
		? extractLocaleFromHeader(event.request)
		: undefined;
	const locale =
		visitorLocale && TRUST_LOCALES.includes(visitorLocale)
			? visitorLocale
			: await fetchDefaultLanguage();
	setLocaleCookie(event, locale);
	return locale;
}

function setLocaleCookie(event: RequestEvent, locale: string) {
	event.cookies.set('CISO_LOCALE', locale, {
		httpOnly: false,
		sameSite: 'lax',
		path: '/',
		secure: true
	});
}

async function savePendingLanguage(event: RequestEvent, user: User) {
	const lang = toLocale(event.cookies.get('ciso-lang-pending'));
	if (!lang) return;

	event.cookies.delete('ciso-lang-pending', { path: '/' });
	try {
		const response = await fetch(`${BASE_API_URL}/user-preferences/`, {
			method: 'PATCH',
			headers: {
				'content-type': 'application/json',
				Authorization: `Token ${event.cookies.get('token')}`
			},
			body: JSON.stringify({ lang })
		});
		if (!response.ok) throw new Error(`status ${response.status}`);
		user.preferences.lang = lang;
	} catch (error) {
		logger.warning('Unable to save the language chosen before login', { error });
	}
}

function applyUserLocale(event: RequestEvent, user: User | undefined) {
	const preferredLanguage = user?.preferences?.lang;
	if (typeof preferredLanguage !== 'string' || preferredLanguage.length === 0) return;

	setLocaleCookie(event, preferredLanguage);
	fallbackLocaleStore.set(event.request, preferredLanguage);
}

async function ensureCsrfToken(event: RequestEvent): Promise<string> {
	let csrfToken = event.cookies.get('csrftoken') || '';
	if (!csrfToken) {
		try {
			const response = await fetchWithRetry(`${BASE_API_URL}/csrf/`, {
				credentials: 'include',
				headers: { 'content-type': 'application/json' }
			});
			if (!response.ok) {
				logger.error('CSRF endpoint returned an error status', {
					status: response.status
				});
				return csrfToken;
			}
			const data = await response.json();
			const token = data?.csrfToken;
			if (typeof token !== 'string' || token.length === 0) {
				logger.error('CSRF endpoint returned an invalid token payload');
				return csrfToken;
			}
			csrfToken = token;
			event.cookies.set('csrftoken', csrfToken, {
				httpOnly: false,
				sameSite: 'lax',
				path: '/',
				secure: true
			});
		} catch (error) {
			logger.error('Unable to fetch CSRF token', { error });
		}
	}
	return csrfToken;
}

function logoutUser(event: RequestEvent) {
	// Preserve the pending theme if MFA expires before an access token is issued
	if (event.cookies.get('token')) {
		event.cookies.delete('ciso-theme-pending', { path: '/' });
	}

	event.cookies.delete('token', {
		path: '/'
	});
	const allauthSessionToken = event.cookies.get('allauth_session_token');
	if (allauthSessionToken) {
		event.cookies.delete('allauth_session_token', { path: '/' });
	}
	redirect(302, `/login?next=${encodeURIComponent(event.url.pathname + event.url.search)}`);
}

async function validateUserSession(event: RequestEvent): Promise<User | null> {
	const token = event.cookies.get('token');
	if (!token) return null;

	const allauthSessionToken = event.cookies.get('allauth_session_token');
	if (!allauthSessionToken) logoutUser(event);

	const res = await fetch(`${BASE_API_URL}/iam/current-user/`, {
		credentials: 'include',
		headers: {
			'content-type': 'application/json',
			Authorization: `Token ${token}`
		}
	});

	if (!res.ok) logoutUser(event);

	return res.json();
}

/**
 * Authenticated JSON, never cached.
 *
 * Every `/fe-api/` route proxies a cookie-authenticated backend call, and the browser
 * cache key is the constant proxy URL rather than the session — so a cached response
 * can outlive a sign-out or an account switch in the same browser. One place rather
 * than 17, and it covers routes nobody has written yet.
 */
const noStoreForFeApi: Handle = async ({ event, resolve }) => {
	const response = await resolve(event);
	if (event.url.pathname.startsWith('/fe-api/')) {
		response.headers.set('Cache-Control', 'no-store');
	}
	return response;
};

/**
 * Keep instances out of search engines. A header rather than a robots.txt Disallow:
 * crawlers blocked by robots.txt never see the noindex and still list known URLs.
 */
const noIndex: Handle = async ({ event, resolve }) => {
	const response = await resolve(event);
	// The primary trust center can opt in; it is the only page that sets this.
	if (!event.locals.indexable) response.headers.set('X-Robots-Tag', 'noindex, nofollow');
	return response;
};

const handleRequest: Handle = async ({ event, resolve }) => {
	// Inbound webhook passthrough: unauthenticated by design (the
	// URL secret is the credential) — skip locale middleware, CSRF-token fetch
	// and session validation, none of which apply to machine deliveries.
	// Same for single-use evidence upload URLs (the token is the credential).
	if (
		event.url.pathname.startsWith('/api/workflows/hooks/') ||
		event.url.pathname.startsWith('/api/evidences/upload/')
	) {
		return resolve(event);
	}

	// No route matched: the 404 page needs no session, CSRF or locale, and without
	// this each unmatched path costs two backend round-trips. route.id is set by now.
	if (!event.route.id) {
		event.locals.featureFlags = loadFeatureFlags();
		// %lang% is an unescaped HTML attribute and CISO_LOCALE is not httpOnly, so the
		// cookie must be validated here the way paraglide would on the normal path.
		const locale = toLocale(event.cookies.get('CISO_LOCALE')) ?? DEFAULT_LANGUAGE;
		return resolve(event, {
			transformPageChunk: ({ html }) =>
				html
					.replace('%lang%', locale)
					.replace('%dir%', getTextDirection(locale))
					.replace('%theme%', '')
		});
	}

	const localeForRequest = await ensureDefaultLocale(event);
	fallbackLocaleStore.set(event.request, localeForRequest);

	// No "url" strategy, so paraglide's request is a same-URL clone; event.request (readonly in Kit 3) is kept
	return paraglideMiddleware(event.request, async ({ locale }) => {
		event.locals.featureFlags = loadFeatureFlags();

		await ensureCsrfToken(event);

		const errorId = new URL(event.request.url).searchParams.get('error');
		if (errorId) {
			setFlash({ type: 'error', message: safeTranslate(errorId) }, event);
			redirect(302, '/login');
		}

		// Skip session validation for SSO authenticate route — the token cookie
		// has just been set by the backend but the allauth session token hasn't
		// been fetched yet; that happens in the page's load function.
		const isSSOAuthenticate = event.url.pathname.endsWith('/sso/authenticate');

		// On demand: the endpoint routes that only proxy a query read none of these.
		event.locals.getUser = memoize(async () => {
			if (isSSOAuthenticate) return null;
			const user = await validateUserSession(event);
			if (user) {
				event.locals.user = user;
				await savePendingLanguage(event, user);
				applyUserLocale(event, user);
			}
			return user;
		});

		// Token-gated, not getUser()-gated: a flag lookup must not pull in current-user.
		const authorized = () => {
			const token = event.cookies.get('token');
			return token
				? { 'content-type': 'application/json', Authorization: `Token ${token}` }
				: undefined;
		};

		event.locals.getSettings = memoize(async () => {
			const headers = authorized();
			if (!headers) return undefined;
			const generalSettings = await fetch(`${BASE_API_URL}/settings/general/object/`, {
				credentials: 'include',
				headers
			});
			if (!generalSettings.ok) {
				logger.error('Error fetching general settings', { status: generalSettings.status });
				error(503, 'Settings unavailable');
			}
			event.locals.settings = await generalSettings.json();
			setUseRiskCategoryLabel(event.locals.settings?.use_risk_category_label);
			return event.locals.settings;
		});

		event.locals.getFeatureFlags = memoize(async () => {
			const headers = authorized();
			if (!headers) return undefined;
			try {
				// `effective`, not the raw row: the raw row stays the admin form's
				// source, and it PUTs the whole body back.
				const featureFlagSettings = await fetch(
					`${BASE_API_URL}/settings/feature-flags/effective/`,
					{
						credentials: 'include',
						headers
					}
				);
				if (!featureFlagSettings.ok) throw new Error(`status ${featureFlagSettings.status}`);
				event.locals.featureflags = (await featureFlagSettings.json()).flags;
			} catch (e) {
				logger.error('Error fetching feature flags', { error: e });
				event.locals.featureflags = {};
			}
			return event.locals.featureflags;
		});

		return await resolve(event, {
			transformPageChunk: ({ html }) => {
				return html
					.replace('%lang%', locale)
					.replace('%dir%', getTextDirection(locale))
					.replace('%theme%', event.locals.user?.preferences?.ui?.theme ?? '');
			}
		});
	});
};

export const handle: Handle = sequence(noIndex, noStoreForFeApi, handleRequest);

// Replaces SvelteKit's default error logger, which printed every unmatched path
// as a two-line stderr entry. A 404 on a path that was never a route is not an
// application error: vulnerability scanners alone can produce tens of thousands
// of those lines. Real failures still go out through the structured logger.
export const handleError: HandleServerError = ({ kind, error, event }) => {
	// Kit 3 also passes error(...) throws and 404s here; only unknown errors are crashes
	if (kind === 'unknown') {
		// The global Error type does not declare Node's syscall code.
		const errno = (e: Error) => (e as NodeJS.ErrnoException).code;
		// `TypeError: fetch failed` serializes to just that: undici puts the
		// reason on `cause`, and the stack says which call made it.
		const cause = error instanceof Error ? error.cause : undefined;
		logger.error('unhandled_server_error', {
			status: 500,
			method: event.request.method,
			// A trust center personal link is a credential.
			path: event.url.pathname.replace(/^(\/trust\/access\/)[^/]+/, '$1REDACTED'),
			error,
			cause:
				cause instanceof Error
					? `${cause.name}: ${cause.message}${errno(cause) ? ` (${errno(cause)})` : ''}`
					: cause,
			stack: error instanceof Error ? error.stack : undefined
		});
	}
};

export const handleFetch: HandleFetch = async ({ request, fetch, event }) => {
	const unsafeMethods = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);
	// Not awaiting getUser(): the CISO_LOCALE cookie carries the same preference.
	const currentLang =
		event.locals.user?.preferences?.lang || event.cookies.get('CISO_LOCALE') || DEFAULT_LANGUAGE;
	const toBackend = request.url.startsWith(BASE_API_URL);
	if (toBackend) {
		// Default to JSON unless the request is already a multipart upload (FormData)
		const ct = request.headers.get('Content-Type') || '';
		if (!ct.includes('multipart')) {
			request.headers.set('Content-Type', 'application/json');
		}
		request.headers.set('Accept-Language', currentLang);

		try {
			// (Note that `getClientAddress` is adapter-dependent)
			request.headers.set('X-Forwarded-For', event.getClientAddress());
		} catch {
			// The above `getClientAddress` can fail if the `ADDRESS_HEADER`/`XFF_DEPTH` config can't resolve the IP.
			const clientAddress = event.platform?.req?.socket?.remoteAddress;
			if (clientAddress !== undefined) {
				request.headers.set('X-Forwarded-For', clientAddress);
			}
		}

		const token = event.cookies.get('token');
		const csrfToken = event.cookies.get('csrftoken');

		if (token) {
			request.headers.append('Authorization', `Token ${token}`);
		}

		// FocusModeMiddleware re-checks the flag and drops the header when it is off,
		// so gating here would only cost a feature-flag round-trip per proxied call.
		const focusFolderId = event.cookies.get('focus_folder_id');
		if (focusFolderId && !event.locals.user?.is_third_party) {
			request.headers.set('X-Focus-Folder-Id', focusFolderId);
		}
		if (unsafeMethods.has(request.method) && csrfToken) {
			request.headers.append('X-CSRFToken', csrfToken);
			request.headers.append('Cookie', `csrftoken=${csrfToken}`);
		}
	}

	if (request.url.startsWith(`${BASE_API_URL}/_allauth/app`)) {
		const allauthSessionToken = event.cookies.get('allauth_session_token');
		if (allauthSessionToken) {
			request.headers.append('X-Session-Token', allauthSessionToken);
		}
		const response = await fetch(request);
		const clonedResponse = response.clone();

		// Session is invalid
		if (clonedResponse.status === 410) logoutUser(event);

		// Skip 401 interception for auth endpoints (/auth/login, /auth/2fa/authenticate, etc.)
		// because 401 is an expected response during login/MFA flows (e.g. "MFA required").
		// Only intercept 401 on account management endpoints (/account/...).
		const isAuthEndpoint = request.url.includes('/_allauth/app/v1/auth/');

		if (clonedResponse.status === 401 && request.method !== 'DELETE' && !isAuthEndpoint) {
			try {
				const data = await clonedResponse.json();
				const flows: Record<string, any>[] = data.data?.flows ?? [];
				const mfaFlow = flows.find((flow) => flow.id === 'mfa_reauthenticate');
				const next = encodeURIComponent(event.url.pathname + event.url.search);

				if (!data.meta?.is_authenticated) {
					// Allauth session has fully expired — force logout
					logoutUser(event);
				} else if (mfaFlow) {
					redirect(
						302,
						`/reauthenticate?method=mfa&types=${(mfaFlow.types ?? []).join(',')}&next=${next}`
					);
				} else if (flows.some((flow) => flow.id === 'reauthenticate')) {
					redirect(302, `/reauthenticate?method=password&next=${next}`);
				}
			} catch (err) {
				if (isRedirect(err)) throw err;
				// Malformed response — force logout to be safe
				logoutUser(event);
			}
		}

		return bufferJsonResponse(response);
	}

	const response = await fetch(request);
	return toBackend ? bufferJsonResponse(response) : response;
};
