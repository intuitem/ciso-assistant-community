import type { LayoutServerLoad } from './$types';
import type { GlobalSettings } from '#lib/utils/types.js';

async function fetchClientSettings(
	fetch: Parameters<LayoutServerLoad>[0]['fetch']
): Promise<GlobalSettings> {
	try {
		const response = await fetch('/settings/client-settings');
		if (!response.ok) {
			console.error('Failed to fetch client settings:', response.status, response.statusText);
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
		const settings = await response.json();
		return { name: 'clientSettings', settings };
	} catch (error) {
		console.error('Error fetching client settings:', error);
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
	const isSSOAuthenticate = untrack(() => url.pathname.startsWith('/sso/authenticate'));
	const clientSettings = isSSOAuthenticate
		? {
				name: 'clientSettings',
				settings: {
					name: '',
					logo: '',
					favicon: '',
					show_images_unauthenticated: false
				}
			}
		: await fetchClientSettings(fetch);
	return {
		featureFlags: locals.featureFlags,
		// getUser is unset on an unmatched (404) route, where the hook skips it: unauthenticated.
		clientSettings: sanitizeClientSettings(clientSettings, Boolean(await locals.getUser?.()))
	};
};
