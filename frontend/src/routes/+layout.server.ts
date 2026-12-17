import type { LayoutServerLoad } from './$types';
import type { GlobalSettings } from '#lib/utils/types.js';
import * as enterprise from '#enterprise/lib/server/client-settings.js';

/** Client settings used by the community edition, and by the enterprise one when it has none. */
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

export const load: LayoutServerLoad = async ({ fetch, locals, url, untrack }) => {
	const isSSOAuthenticate = untrack(() => url.pathname.startsWith('/sso/authenticate'));
	const clientSettings = isSSOAuthenticate
		? null
		: await enterprise.loadClientSettings?.({ fetch, locals });

	return {
		featureFlags: locals.featureFlags,
		clientSettings: clientSettings ?? makeEmptyClientSettings()
	};
};
