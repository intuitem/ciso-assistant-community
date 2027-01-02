import { BASE_API_URL } from '#lib/utils/constants.js';
import { fetchAllPages } from '#lib/utils/pagination.js';
import type { SetupPreset } from '#lib/utils/setup.js';
import { getLocale } from '#paraglide/runtime.js';
import { redirect } from '@sveltejs/kit';
import type { PageServerLoad } from './$types';

export const load: PageServerLoad = async ({ fetch, parent }) => {
	const { user } = await parent();
	if (!user?.is_admin) redirect(302, '/');
	const fetchList = (endpoint: string) =>
		fetchAllPages(fetch, `${BASE_API_URL}/${endpoint}`).catch(() => []);
	const [presets, domains] = (await Promise.all([
		fetchList('presets/'),
		fetchList('folders/?content_type=DO')
	])) as [SetupPreset[], { id: string; name: string }[]];
	const locale = getLocale();
	return {
		user,
		domains: domains.map(({ id, name }) => ({ id, name })),
		presets: presets.map((preset) => ({ ...preset, ...preset.translations?.[locale] })),
		title: 'setupWizard'
	};
};
