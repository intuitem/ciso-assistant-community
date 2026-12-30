interface SSOInfo {
	is_enabled?: boolean;
	auto_login?: boolean;
}

// What `page.url` and a plain `URL` have in common (the former is read-only).
interface LoginURL {
	search: string;
	searchParams: Pick<URLSearchParams, 'has' | 'get'>;
}

// The login page and everything below it (`/login/mfa/…`).
const LOGIN_PAGE = /^\/login(\/|[?#]|$)/;
// Where the questionnaire email sends respondents. Many are third parties with a
// local password and no account at the identity provider, so these pages show
// the form; an internal respondent clicks the SSO button.
const RESPONDENT_PAGE = /^\/auditee-/;

/**
 * Whether the login page skips the form and goes straight to the identity
 * provider.
 *
 * `/login?sso` always does. With the automatic redirect setting, so does a visit
 * carrying `next`: that is how every "no session" redirect arrives, whereas
 * logout, SSO errors and the password flows land on plain `/login`. Plain
 * `/login` therefore always shows the form, which keeps logout effective, does
 * not loop when the SSO sign-in itself fails, and is how users with a local
 * password get in.
 *
 * A session refused right after the sign-in does not come back here with `next`:
 * the SSO callback (`/sso/authenticate`) checks it first and lands on plain
 * `/login`. Not covered: a page refusing a session the callback accepted (the
 * allauth endpoints behind profile settings and MFA setup) still does, through
 * `logoutUser` in hooks.server.ts, and goes round again.
 */
export function shouldRedirectToSSO(url: LoginURL, ssoInfo: SSOInfo | null | undefined): boolean {
	if (!ssoInfo?.is_enabled) return false;
	if (url.searchParams.has('sso')) return true;
	// A form action URL (`?/login&next=…`) carries `next` too, and is what the
	// page is rendered at when a password is submitted before hydration.
	const isFormAction = url.search.startsWith('?/');
	if (ssoInfo.auto_login !== true || isFormAction) return false;
	// `next` pointing back at the login page is not a visit to the application. It
	// is how a sign-in that failed after the callback returns: the leftover token
	// makes `logoutUser` redirect from `/login` to `/login?next=/login`, and
	// redirecting again from there would loop.
	const next = url.searchParams.get('next');
	return next !== null && !LOGIN_PAGE.test(next) && !RESPONDENT_PAGE.test(next);
}
