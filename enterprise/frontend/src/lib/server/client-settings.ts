import { logger } from '#lib/server/logger.js';
import type { GlobalSettings } from '#lib/utils/types.js';

async function fetchClientSettings(fetch: typeof globalThis.fetch): Promise<GlobalSettings | null> {
	try {
		const response = await fetch('/settings/client-settings');
		if (!response.ok) {
			logger.error('Failed to fetch client settings', {
				status: response.status,
				statusText: response.statusText
			});
			return null;
		}
		const settings = await response.json();
		return { name: 'clientSettings', settings };
	} catch (error) {
		logger.error('Error fetching client settings', { error });
		return null;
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

/** The client's name, logo and favicon, or `null` if they can't be fetched. */
export async function loadClientSettings({
	fetch,
	locals
}: {
	fetch: typeof globalThis.fetch;
	locals: App.Locals;
}): Promise<GlobalSettings | null> {
	const clientSettings = await fetchClientSettings(fetch);
	if (!clientSettings) return null;
	return sanitizeClientSettings(clientSettings, Boolean(await locals.getUser()));
}
