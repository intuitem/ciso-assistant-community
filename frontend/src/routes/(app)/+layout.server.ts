import type { LayoutServerLoad } from './$types';
import { redirect } from '@sveltejs/kit';
import { loadFlash } from 'sveltekit-flash-message/server';

import { countOpenTasks } from '#lib/utils/vendorTasks.js';
import { BASE_API_URL } from '#lib/utils/constants.js';
import { logger } from '#lib/server/logger.js';
import * as enterprise from '#enterprise/lib/server/app-layout.js';
import {
	PUBLIC_LICENSE_EXPIRATION_NOTIFY_DAYS,
	PUBLIC_LICENSE_EXPIRATION_MESSAGE
} from '$app/env/public';

const loginPageRegex = /^[a-zA-Z0-9]+:\/\/[^\/]+\/login\/?.*$/;

/** Return the number of risk acceptances waiting for the user's approval. */
async function loadPendingRiskAcceptances(fetch: typeof globalThis.fetch): Promise<number> {
	try {
		const res = await fetch(`${BASE_API_URL}/risk-acceptances/waiting/`);
		if (res.ok) return (await res.json()).count ?? 0;
		logger.error('Failed to fetch waiting risk acceptances', {
			status: res.status,
			statusText: res.statusText
		});
	} catch (error) {
		logger.error('Error fetching waiting risk acceptances', { error });
	}
	return 0;
}

export const load = loadFlash(async ({ fetch, locals, url, request }) => {
	const user = await locals.getUser();
	if (!user && !url.pathname.includes('/login')) {
		redirect(302, `/login?next=${url.pathname}`);
	}

	const [settings, featureflags] = await Promise.all([
		locals.getSettings(),
		locals.getFeatureFlags()
	]);

	if (
		user &&
		settings?.enforce_mfa &&
		!user.has_mfa_enabled &&
		!user.is_superuser &&
		user.is_local &&
		!user.is_sso &&
		!url.pathname.startsWith('/setup-mfa') &&
		!url.pathname.startsWith('/reauthenticate')
	) {
		redirect(302, '/setup-mfa');
	}

	// Focus mode and the license status are enterprise edition features
	const focusModeEnabled = user && featureflags?.focus_mode && !user.is_third_party;
	const orgTree = focusModeEnabled ? ((await enterprise.loadFocusModeTree?.(fetch)) ?? null) : null;
	const licenseStatus = (await enterprise.loadLicenseStatus?.(fetch)) ?? {};

	const fromLogin = Boolean(user) && loginPageRegex.test(request.headers.get('referer') ?? '');
	const pendingRiskAcceptanceCount = fromLogin ? await loadPendingRiskAcceptances(fetch) : 0;

	const LICENSE_EXPIRATION_NOTIFY_DAYS = PUBLIC_LICENSE_EXPIRATION_NOTIFY_DAYS ?? 7;
	const LICENSE_EXPIRATION_MESSAGE = PUBLIC_LICENSE_EXPIRATION_MESSAGE ?? '';

	const openTasks =
		user?.is_third_party && featureflags?.tasks !== false ? await countOpenTasks(fetch) : 0;

	return {
		user,
		openTasks,
		settings,
		featureflags,
		licenseStatus,
		LICENSE_EXPIRATION_NOTIFY_DAYS,
		LICENSE_EXPIRATION_MESSAGE,
		orgTree,
		pendingRiskAcceptanceCount
	};
}) satisfies LayoutServerLoad;
