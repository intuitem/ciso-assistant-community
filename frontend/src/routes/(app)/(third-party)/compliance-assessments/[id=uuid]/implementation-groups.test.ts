import { describe, expect, it } from 'vitest';
import {
	availableImplementationGroups,
	matchesImplementationGroups
} from './implementation-groups';
import type { Node } from './types';

const definition = [
	{ ref_id: 'B', name: 'basic' },
	{ ref_id: 'BK', name: 'basic - key measures' }
];

const node = (implementation_groups: string[] | null, children: Record<string, Node> = {}) =>
	({ implementation_groups, children, assessable: true }) as Node;

describe('availableImplementationGroups', () => {
	it('offers every group when the audit has no selection', () => {
		expect(availableImplementationGroups(definition, [])).toEqual(definition);
		expect(availableImplementationGroups(definition, null)).toEqual(definition);
	});

	it('offers only the subset selected in the audit', () => {
		expect(availableImplementationGroups(definition, ['BK'])).toEqual([definition[1]]);
	});

	it('offers nothing when the framework has no groups', () => {
		expect(availableImplementationGroups(null, [])).toEqual([]);
	});
});

describe('matchesImplementationGroups', () => {
	it('matches a node in any of the groups', () => {
		expect(matchesImplementationGroups(node(['B', 'BK']), ['BK'])).toBe(true);
		expect(matchesImplementationGroups(node(['B']), ['BK'])).toBe(false);
		expect(matchesImplementationGroups(node(null), ['BK'])).toBe(false);
	});

	it('keeps a parent whose descendant matches', () => {
		const parent = node(['B'], { a: node(null, { b: node(['BK']) }) });
		expect(matchesImplementationGroups(parent, ['BK'])).toBe(true);
	});
});
