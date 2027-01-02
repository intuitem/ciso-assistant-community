import { navData } from '#lib/components/SideBar/navData.js';
import { ADVANCED_ENTRIES } from '#lib/components/SideBar/navVisibility.js';
import { describe, expect, it } from 'vitest';
import { domainErrorMessage, menuPreview, rankPresets, type SetupPreset } from './setup';

const preset = (id: string, goals: string[], labels: string[], steps_count = 8): SetupPreset => ({
	id,
	name: id,
	description: '',
	labels,
	steps_count,
	profile: { setup_goals: goals },
	scaffolded_objects: []
});

const PRESETS = [
	preset('iso', ['basics', 'cert'], ['BASELINE', 'ISO'], 26),
	preset('soc2', ['basics', 'cert'], ['BASELINE', 'US'], 9),
	preset('saas', ['basics', 'cert'], ['BASELINE', 'CLOUD', 'SMB', 'EU']),
	preset('cisa', ['basics'], ['BASELINE', 'SMB', 'US'], 4),
	preset('anssi', ['basics'], ['BASELINE', 'SMB', 'FRANCE']),
	preset('ce', ['basics'], ['BASELINE', 'SMB', 'UK'], 3),
	preset('pgssi', ['basics'], ['BASELINE', 'HEALTH', 'FRANCE'], 3),
	preset('nis2', ['reg'], ['NIS2', 'EU'], 7),
	preset('dora', ['reg'], ['DORA', 'FINANCE', 'EU']),
	preset('other', [], ['BASELINE'])
];

const rank = (goal: 'basics' | 'cert' | 'reg', country = '', sector = '', size = '') => {
	const { choices, noMatch, recommended } = rankPresets(PRESETS, goal, { country, sector, size });
	return { ids: choices.map((choice) => choice.preset.id), noMatch, recommended };
};

describe('rankPresets', () => {
	it('puts the best match first', () => {
		expect(rank('basics', 'US', '', 'SMB').recommended).toBe('cisa');
		expect(rank('basics', 'FRANCE', '', 'SMB').recommended).toBe('anssi');
		expect(rank('basics', 'FRANCE', 'HEALTH').recommended).toBe('pgssi');
		expect(rank('reg', 'GERMANY').recommended).toBe('nis2');
		expect(rank('reg', 'FRANCE', 'FINANCE').recommended).toBe('dora');
	});

	it('starts with a short list, and recommends nothing, when nothing is answered', () => {
		expect(rank('basics')).toMatchObject({ ids: ['ce', 'cisa', 'anssi'], recommended: null });
	});

	it('leaves out what is made for another country, except certifications', () => {
		expect(rank('basics', 'FRANCE').ids).not.toContain('cisa');
		expect(rank('cert', 'FRANCE').ids).toEqual(['iso', 'saas', 'soc2']);
	});

	it('borrows short measures from elsewhere rather than offer only a certification', () => {
		for (const country of ['OTHER', 'GERMANY']) {
			expect(rank('basics', country, '', 'SMB')).toEqual({
				ids: ['ce', 'cisa', 'iso'],
				noMatch: true,
				recommended: null
			});
		}
	});

	it('recommends the cloud programme to cloud companies only', () => {
		expect(rank('basics', 'GERMANY', 'CLOUD').recommended).toBe('saas');
		expect(rank('cert', 'GERMANY', 'CLOUD').recommended).toBe('saas');
		expect(rank('cert', 'GERMANY').recommended).toBe('iso');
	});

	it('shows the closest ones when nothing fits', () => {
		expect(rank('reg', 'US')).toMatchObject({ noMatch: true, recommended: null });
		expect(rank('reg', 'US').ids).toHaveLength(2);
	});

	it('has nothing to recommend without presets', () => {
		for (const goal of ['basics', 'cert', 'reg'] as const) {
			expect(rankPresets([], goal, { country: '', sector: '', size: '' })).toEqual({
				choices: [],
				noMatch: false,
				recommended: null
			});
		}
	});
});

describe('menu preview', () => {
	it('leaves out the modules that are off', () => {
		const flags = { compliance: false, risk_management: true };
		const names = menuPreview(flags, { is_admin: true, roles: [] } as any).map((s) => s.name);
		expect(names).not.toContain('compliance');
	});

	it('leaves the advanced entries out of a short menu', () => {
		const user = {
			is_admin: true,
			roles: [],
			permission_sets: [
				['view_assetclass', 'view_team', 'view_filteringlabel', 'view_threat', 'view_asset']
			]
		} as any;
		const entries = (short: boolean) => menuPreview({}, user, short).flatMap((s) => s.items);
		const hidden = entries(false).filter((name) => !entries(true).includes(name));
		expect(hidden.length).toBeGreaterThan(0);
		for (const name of hidden) expect(ADVANCED_ENTRIES).toContain(name);
	});

	it('hides only entries that exist', () => {
		const names = navData.items.flatMap((section) => section.items.map((item) => item.name));
		for (const name of ADVANCED_ENTRIES) expect(names).toContain(name);
	});
});

describe('domainErrorMessage', () => {
	it('blames a duplicate only for a duplicate', () => {
		const duplicate = 'Acme is already used in this scope. Please choose another value.';
		expect(domainErrorMessage([duplicate])).toBe('Name already exists');
		const slash = "The name cannot contain '/' for a Folder.";
		expect(domainErrorMessage([slash])).toBe(slash);
	});
});
