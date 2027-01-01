import { BASE_API_URL } from '#lib/utils/constants.js';
import { fetchAllPages } from '#lib/utils/pagination.js';
import type { SetupPreset } from '#lib/utils/setup.js';
import { getLocale } from '#paraglide/runtime.js';
import { redirect } from '@sveltejs/kit';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ fetch, parent }) => {
	const { user } = await parent();
	if (!user?.is_admin) redirect(302, '/');
	const presets = (await fetchAllPages(fetch, `${BASE_API_URL}/presets/`).catch(
		() => []
	)) as SetupPreset[];
	const locale = getLocale();
	return {
		user,
		presets: presets.map((preset) => ({ ...preset, ...preset.translations?.[locale] })),
		title: 'setupWizard'
	};
};
