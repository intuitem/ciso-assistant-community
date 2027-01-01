import { navData } from '#lib/components/SideBar/navData.js';
import { canSeeNavItem } from '#lib/components/SideBar/navVisibility.js';
import { getSidebarVisibleItems } from '#lib/utils/sidebar-config.js';
import type { User } from '#lib/utils/types.js';

export type Goal = 'basics' | 'cert' | 'reg' | 'risk' | 'vendor' | 'demo';

/** Values are labels of the preset libraries, plus OTHER and LARGE that no library carries. */
export interface Organisation {
	country: string;
	sector: string;
	size: string;
}

export interface SetupPreset {
	id: string;
	name: string;
	description: string | null;
	labels: string[];
	steps_count: number;
	profile: { setup_goals?: string[] } | null;
	feature_flags: { enable?: string[] } | null;
	scaffolded_objects: { type: string; count: number }[];
	translations?: Record<string, { name?: string; description?: string }>;
}

const PLACES = ['BELGIUM', 'FRANCE', 'GERMANY', 'HUNGARY', 'UK', 'US', 'EU'];
const EU_COUNTRIES = ['BELGIUM', 'FRANCE', 'GERMANY', 'HUNGARY'];
const SECTORS = ['FINANCE', 'GOVERNMENT', 'HEALTH'];
const MAX_CHOICES = 3;

/** The starting points of a goal, best match first. */
export function rankPresets(presets: SetupPreset[], goal: Goal, organisation: Organisation) {
	const { country, sector, size } = organisation;
	const mine = [
		country,
		EU_COUNTRIES.includes(country) ? 'EU' : '',
		sector,
		size === 'SMB' ? 'SMB' : ''
	].filter(Boolean);

	const all = presets
		.filter((preset) => preset.profile?.setup_goals?.includes(goal))
		.map((preset) => {
			const { labels } = preset;
			const matches = mine.filter((label) => labels.includes(label));
			const hasPlace = labels.some((label) => PLACES.includes(label));
			const presetSector = labels.find((label) => SECTORS.includes(label));
			const wrong =
				Boolean(country && hasPlace && !matches.some((label) => PLACES.includes(label))) ||
				Boolean(sector && presetSector && presetSector !== sector);
			// Country weighs most, then sector, then size.
			let score = 0;
			for (const label of matches) {
				score += label === 'EU' ? 2 : label === 'SMB' ? 3 : SECTORS.includes(label) ? 4 : 8;
			}
			if (wrong) score -= 20;
			if (!country && hasPlace) score -= 1;
			if (!sector && presetSector) score -= 10;
			if (size === 'LARGE' && labels.includes('SMB')) score -= 3;
			// A certification programme is a heavy way to begin with the basics.
			if (goal === 'basics' && preset.profile?.setup_goals?.includes('cert')) score -= 2;
			return { preset, matches, wrong, score };
		})
		.sort((a, b) => b.score - a.score || a.preset.steps_count - b.preset.steps_count);

	const fitting = all.filter((choice) => !choice.wrong);
	const noMatch = all.length > 0 && fitting.length === 0;
	// A certification is a choice of its own: one from elsewhere ranks last but stays visible.
	const choices = (goal === 'cert' || noMatch ? all : fitting).slice(0, MAX_CHOICES);
	const recommended =
		!noMatch && (choices[0]?.matches.length > 0 || goal === 'cert') ? choices[0].preset.id : null;
	return { choices, noMatch, recommended };
}

/** The flags once a preset is applied: the backend turns off every one it does not list. */
export function flagsAfterPreset(
	current: Record<string, boolean>,
	preset: Pick<SetupPreset, 'feature_flags'>
): Record<string, boolean> {
	const enabled = preset.feature_flags?.enable ?? [];
	return Object.fromEntries(
		Object.entries(current).map(([flag, value]) => [
			flag,
			flag === 'journeys' ? value : enabled.includes(flag)
		])
	);
}

/** Names of the menu sections and entries this user would see with these flags. */
export function menuPreview(flags: Record<string, boolean>, user: User) {
	const visible = getSidebarVisibleItems(flags) as Record<string, boolean | undefined>;
	return navData.items
		.filter((section) => visible[section.name] !== false)
		.map((section) => ({
			name: section.name,
			items: section.items
				.filter((item) => visible[item.name] !== false && canSeeNavItem(item, user))
				.map((item) => item.name)
		}))
		.filter((section) => section.items.length > 0);
}
