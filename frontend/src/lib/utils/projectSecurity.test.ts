import { describe, expect, it } from 'vitest';
import {
	issueLabels,
	progressChart,
	projectsHref,
	reasonLabel,
	tierChart,
	type SecurityOverview
} from './projectSecurity';

const overview: SecurityOverview = {
	counts: { open: 7, not_qualified: 1, tier_not_visible: 1 },
	tiers: [
		{ id: 't1', name: 'critical', hexcolor: '#f00' },
		{ id: 't2', name: 'standard', hexcolor: '#0f0' }
	],
	domains: [
		{ id: 'd1', name: 'Retail', counts: { t1: 2, not_qualified: 1 } },
		{ id: 'd2', name: 'IT', counts: { t1: 1, t2: 1, tier_not_visible: 1 } },
		{ id: null, name: null, counts: { t1: 1 } }
	],
	progress: { t1: { in_progress: 3, done: 1 } }
};

describe('project security overview', () => {
	it('adds up the domains and opens the list behind each segment', () => {
		const chart = tierChart(overview);
		// Bottom-up: the total is drawn last, on top.
		expect(chart.categories.slice(0, 3)).toEqual(['--', 'IT', 'Retail']);
		expect(chart.series.map(({ data }) => data)).toEqual([
			[1, 1, 2, 4],
			[null, 1, null, 1],
			[null, null, 1, 1],
			[null, 1, null, 1]
		]);
		expect(chart.hrefAt(3, 0)).toBe(projectsHref({ tier: 't1' }));
		expect(chart.hrefAt(2, 2)).toBe('/projects/security?security_status=not_qualified&folder=d1');
		expect(chart.hrefAt(1, 1)).toBe('/projects/security?main_asset__security_tier=t2&folder=d2');
		// A domain out of sight cannot be a filter.
		expect(chart.hrefAt(0, 0)).toBeUndefined();
	});

	it('leaves out unused steps and tiers without progress', () => {
		const chart = progressChart(overview);
		expect(chart.categories).toHaveLength(1);
		expect(chart.hrefAt(0, 1)).toBe(
			'/projects/security?security_status=done&main_asset__security_tier=t1'
		);
	});

	it('tells a gap from the absence of issues', () => {
		const none = { findings: 0, risks: 0, assessed: false, no_tolerance: false };
		expect(issueLabels(none)).toEqual(['Not assessed']);
		expect(issueLabels({ ...none, assessed: true })).toEqual(['None']);
		expect(issueLabels({ ...none, assessed: true, no_tolerance: true })).toEqual([
			'Risk tolerance not set'
		]);
		expect(issueLabels({ ...none, assessed: true, findings: 1, risks: 2 })).toEqual([
			'1 serious finding',
			'2 risks above tolerance'
		]);
	});

	it('words due dates', () => {
		expect([3, 0, -2].map((days) => reasonLabel({ code: 'due', days }))).toEqual([
			'Due in 3 days',
			'Due today',
			'2 days late'
		]);
	});
});
