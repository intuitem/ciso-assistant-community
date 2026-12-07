import type { LayoutServerLoad } from './$types';
import { redirect } from '@sveltejs/kit';
import { loadFlash } from 'sveltekit-flash-message/server';

import { BASE_API_URL, IS_ENTERPRISE } from '#lib/utils/constants.js';
import { countOpenTasks } from '#lib/utils/vendorTasks.js';
import { logger } from '#lib/server/logger.js';
import {
	PUBLIC_LICENSE_EXPIRATION_NOTIFY_DAYS,
	PUBLIC_LICENSE_EXPIRATION_MESSAGE
} from '$app/env/public';

export const load = loadFlash(async ({ fetch, locals, url }) => {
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

	// Accessible folder tree for the Focus Mode selector
	let orgTree: {
		name: string;
		uuid: string | null;
		viewable?: boolean;
		children?: unknown[];
	} | null = null;
	let licenseStatus = {};

	if (IS_ENTERPRISE) {
		const focusModeEnabled = featureflags?.focus_mode ?? false;
		if (user && focusModeEnabled && !user.is_third_party) {
			try {
				const treeRes = await fetch(
					`${BASE_API_URL}/folders/org_tree/?include_perimeters=false&no_focus=true`
				);
				if (treeRes.ok) {
					orgTree = await treeRes.json();
				}
			} catch (error) {
				logger.error('Failed to fetch folder tree for focus mode', { error });
			}
		}

		try {
			const licenseRes = await fetch(`${BASE_API_URL}/license-status/`);
			if (licenseRes.ok) {
				licenseStatus = await licenseRes.json();
			} else {
				logger.error('Failed to fetch license status', {
					status: licenseRes.status,
					statusText: licenseRes.statusText
				});
			}
		} catch (error) {
			logger.error('Error fetching license status', { error });
		}
	}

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
		orgTree
	};
}) satisfies LayoutServerLoad;
