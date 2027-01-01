import { describe, expect, it } from 'vitest';
import { flagsAfterPreset, menuPreview, rankPresets, type SetupPreset } from './setup';

const preset = (id: string, goals: string[], labels: string[], steps_count = 8): SetupPreset => ({
	id,
	name: id,
	description: '',
	labels,
	steps_count,
	profile: { setup_goals: goals },
	feature_flags: {},
	scaffolded_objects: []
});

const PRESETS = [
	preset('iso', ['basics', 'cert'], ['BASELINE', 'ISO'], 26),
	preset('soc2', ['basics', 'cert'], ['BASELINE', 'US'], 9),
	preset('saas', ['basics', 'cert'], ['BASELINE', 'SMB', 'EU']),
	preset('cisa', ['basics'], ['BASELINE', 'SMB', 'US'], 4),
	preset('anssi', ['basics'], ['BASELINE', 'SMB', 'FRANCE']),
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
		expect(rank('basics')).toMatchObject({ ids: ['cisa', 'anssi', 'iso'], recommended: null });
	});

	it('leaves out what is made for another country, except certifications', () => {
		expect(rank('basics', 'FRANCE').ids).not.toContain('cisa');
		expect(rank('cert', 'FRANCE').ids).toEqual(['saas', 'iso', 'soc2']);
	});

	it('shows the closest ones when nothing fits', () => {
		expect(rank('reg', 'US')).toMatchObject({ noMatch: true, recommended: null });
		expect(rank('reg', 'US').ids).toHaveLength(2);
	});
});

describe('menu preview', () => {
	it('keeps only what the preset enables', () => {
		const flags = flagsAfterPreset(
			{ journeys: true, compliance: true, risk_management: false, bia: true },
			{ feature_flags: { enable: ['risk_management'] } }
		);
		expect(flags).toEqual({
			journeys: true,
			compliance: false,
			risk_management: true,
			bia: false
		});
		const names = menuPreview(flags, { is_admin: true, roles: [] } as any).map((s) => s.name);
		expect(names).not.toContain('compliance');
	});
});
