import { BASE_API_URL } from '#lib/utils/constants.js';
import { fetchAllPages } from '#lib/utils/pagination.js';
import { discardBody } from '#lib/utils/responses.js';
import type { SetupPreset } from '#lib/utils/setup.js';
import { m } from '#paraglide/messages.js';
import { getLocale } from '#paraglide/runtime.js';
import { error, redirect } from '@sveltejs/kit';
import type { PageServerLoad } from './$types';

type Domain = { id: string; name: string };
type Flags = Record<string, boolean>;
/** The modules on after each preset, and after the demo data. */
type FlagsAfter = { presets: Record<string, Flags>; demo: Flags };

export const load: PageServerLoad = async ({ fetch, parent }) => {
	const { user } = await parent();
	if (!user?.is_admin) redirect(302, '/');
	// The menu belongs to everyone here: once it is in use, a goal only adds to it.
	const isNewInstance = user.accessible_domains.length === 0;
	const fetchFlags = async () => {
		const res = await fetch(
			`${BASE_API_URL}/presets/flags-preview/?keep_enabled_modules=${!isNewInstance}`
		);
		if (res.ok) return res.json();
		await discardBody(res);
		throw new Error(`flags preview: ${res.status}`);
	};
	// An empty list would read as "nothing to start from": say that loading failed instead.
	const [presets, domains, flagsAfter] = (await Promise.all([
		fetchAllPages(fetch, `${BASE_API_URL}/presets/`),
		fetchAllPages(fetch, `${BASE_API_URL}/folders/?content_type=DO`),
		fetchFlags()
	]).catch(() => error(503, m.setupFailed()))) as [SetupPreset[], Domain[], FlagsAfter];
	const locale = getLocale();
	return {
		user,
		isNewInstance,
		flagsAfter,
		domains: domains.map(({ id, name }) => ({ id, name })),
		presets: presets.map((preset) => ({ ...preset, ...preset.translations?.[locale] })),
		title: 'setupWizard'
	};
};
