import type { LayoutServerLoad } from './$types';
import type { GlobalSettings } from '#lib/utils/types.js';
import { IS_ENTERPRISE } from '#lib/utils/constants.js';
import { logger } from '#lib/server/logger.js';

/** Client settings used by the community edition. */
function makeEmptyClientSettings(): GlobalSettings {
	return {
		name: 'clientSettings',
		settings: {
			name: '',
			logo: '',
			favicon: '',
			show_images_unauthenticated: false
		}
	};
}

async function fetchClientSettings(
	fetch: Parameters<LayoutServerLoad>[0]['fetch']
): Promise<GlobalSettings> {
	try {
		const response = await fetch('/settings/client-settings');
		if (!response.ok) {
			logger.error('Failed to fetch client settings', {
				status: response.status,
				statusText: response.statusText
			});
			return makeEmptyClientSettings();
		}
		const settings = await response.json();
		return { name: 'clientSettings', settings };
	} catch (error) {
		logger.error('Error fetching client settings', { error });
		return makeEmptyClientSettings();
	}
}

function sanitizeClientSettings(
	clientSettings: GlobalSettings,
	isAuthenticated: boolean
): GlobalSettings {
	if (isAuthenticated || clientSettings.settings.show_images_unauthenticated === true) {
		return clientSettings;
	}
	return {
		...clientSettings,
		settings: {
			...clientSettings.settings,
			name: '',
			logo: '',
			favicon: '',
			logo_hash: '',
			favicon_hash: ''
		}
	};
}

export const load: LayoutServerLoad = async ({ fetch, locals, url, untrack }) => {
	if (!IS_ENTERPRISE) {
		return { featureFlags: locals.featureFlags, clientSettings: makeEmptyClientSettings() };
	}

	const isSSOAuthenticate = untrack(() => url.pathname.startsWith('/sso/authenticate'));
	const clientSettings = isSSOAuthenticate
		? makeEmptyClientSettings()
		: await fetchClientSettings(fetch);
	return {
		featureFlags: locals.featureFlags,
		clientSettings: sanitizeClientSettings(clientSettings, Boolean(await locals.getUser()))
	};
};
