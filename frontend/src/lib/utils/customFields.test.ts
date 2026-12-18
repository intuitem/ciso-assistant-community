import { describe, expect, it } from 'vitest';
import {
	customFieldFlattener,
	folderParentsFromTree,
	hasSharedChoiceKeys,
	scopeSharedChoiceDefs,
	type CustomFieldDef
} from './customFields';

const def = (overrides: Partial<CustomFieldDef>): CustomFieldDef => ({
	id: 'id',
	key: 'review_state',
	label_localized: 'Review state',
	field_type: 'choice',
	choices: [
		{ value: 'in_review', label_localized: 'In review' },
		{ value: 'done', label_localized: 'Done' }
	],
	...overrides
});

describe('customFieldFlattener', () => {
	it('prefixes keys and keeps values when no definition is known', () => {
		expect(customFieldFlattener()({ vendor: 'acme', seats: 3, active: false })).toEqual({
			cf__vendor: 'acme',
			cf__seats: 3,
			cf__active: false
		});
	});

	it('shows the label of a choice value', () => {
		expect(customFieldFlattener([def({})])({ review_state: 'in_review' })).toEqual({
			cf__review_state: 'In review'
		});
	});

	it('shows the labels of multiple-choice values', () => {
		const tags = def({ key: 'tags', field_type: 'multi_choice' });
		expect(customFieldFlattener([tags])({ tags: ['done', 'in_review'] })).toEqual({
			cf__tags: ['Done', 'In review']
		});
	});

	it('keeps a value that matches no choice', () => {
		expect(customFieldFlattener([def({})])({ review_state: 'retired' })).toEqual({
			cf__review_state: 'retired'
		});
	});

	it('does not relabel a text field that shares a choice value', () => {
		const text = def({ key: 'note', field_type: 'text', choices: [] });
		expect(customFieldFlattener([text, def({})])({ note: 'done' })).toEqual({ cf__note: 'done' });
	});

	it('handles keys named like Object properties', () => {
		const flatten = customFieldFlattener([def({ key: 'constructor' })]);
		expect(flatten({ constructor: 'done', toString: 'plain', valueOf: 'done' })).toEqual({
			cf__constructor: 'Done',
			cf__toString: 'plain',
			cf__valueOf: 'done'
		});
	});

	describe('with a key defined in sibling domains', () => {
		const domainA = def({ id: 'a', folder: { id: 'A' } });
		const domainB = def({
			id: 'b',
			folder: { id: 'B' },
			choices: [
				{ value: 'in_review', label_localized: 'In review' },
				{ value: 'done', label_localized: 'Rejected' },
				{ value: 'blocked', label_localized: 'Blocked' }
			]
		});
		const parents = new Map([
			['root', null],
			['A', 'root'],
			['A1', 'A'],
			['B', 'root']
		]);

		it('uses the definition of the row folder', () => {
			const flatten = customFieldFlattener([domainA, domainB]);
			expect(flatten({ review_state: 'done' }, 'A')).toEqual({ cf__review_state: 'Done' });
			expect(flatten({ review_state: 'done' }, 'B')).toEqual({ cf__review_state: 'Rejected' });
		});

		it('uses the definition of a parent folder once scopes are known', () => {
			const flatten = customFieldFlattener(scopeSharedChoiceDefs([domainA, domainB], parents));
			expect(flatten({ review_state: 'done' }, 'A1')).toEqual({ cf__review_state: 'Done' });
		});

		it('keeps the stored value rather than borrow a label that may be another domain’s', () => {
			const flatten = customFieldFlattener([domainA, domainB]);
			expect(flatten({ review_state: 'done' }, 'A1')).toEqual({ cf__review_state: 'done' });
			expect(flatten({ review_state: 'done' })).toEqual({ cf__review_state: 'done' });
		});

		it('still uses a label every definition agrees on', () => {
			const flatten = customFieldFlattener([domainA, domainB]);
			expect(flatten({ review_state: 'in_review' }, 'A1')).toEqual({
				cf__review_state: 'In review'
			});
			expect(flatten({ review_state: 'in_review' })).toEqual({ cf__review_state: 'In review' });
		});

		it('keeps a value only some definitions have when the row cannot be bound to one', () => {
			// Scopes are empty when the folder tree could not be loaded.
			const flatten = customFieldFlattener(scopeSharedChoiceDefs([domainA, domainB], new Map()));
			expect(flatten({ review_state: 'blocked' }, 'A1')).toEqual({ cf__review_state: 'blocked' });
			expect(flatten({ review_state: 'blocked' })).toEqual({ cf__review_state: 'blocked' });
			expect(flatten({ review_state: ['blocked', 'in_review'] }, 'A1')).toEqual({
				cf__review_state: ['blocked', 'In review']
			});
		});

		it('does not use a sibling’s choice the row definition lacks', () => {
			const flatten = customFieldFlattener([domainA, domainB]);
			expect(flatten({ review_state: 'blocked' }, 'A')).toEqual({ cf__review_state: 'blocked' });
		});
	});
});

describe('scopeSharedChoiceDefs', () => {
	const parents = new Map([
		['root', null],
		['A', 'root'],
		['A1', 'A'],
		['B', 'root']
	]);

	it('leaves definitions alone when no key is shared', () => {
		const defs = [def({ folder: { id: 'A' } }), def({ key: 'tier', folder: { id: 'B' } })];
		expect(hasSharedChoiceKeys(defs)).toBe(false);
		expect(scopeSharedChoiceDefs(defs, parents)).toBe(defs);
	});

	it('scopes shared definitions to their folder and its descendants', () => {
		const defs = [
			def({ id: 'a', folder: { id: 'A' } }),
			def({ id: 'b', folder: 'B' }),
			def({ id: 'c', key: 'tier', folder: { id: 'A' } })
		];
		expect(hasSharedChoiceKeys(defs)).toBe(true);
		const [a, b, c] = scopeSharedChoiceDefs(defs, parents);
		expect(a.scope_folder_ids).toEqual(['A', 'A1']);
		expect(b.scope_folder_ids).toEqual(['B']);
		expect(c.scope_folder_ids).toBeUndefined();
	});

	it('gives an empty scope to a definition whose folder is not visible', () => {
		const defs = [
			def({ id: 'a', folder: { id: 'hidden' } }),
			def({ id: 'b', folder: { id: 'B' } })
		];
		expect(scopeSharedChoiceDefs(defs, parents)[0].scope_folder_ids).toEqual([]);
	});
});

describe('folderParentsFromTree', () => {
	it('maps each folder of the tree to its parent', () => {
		const tree = {
			uuid: 'root',
			children: [{ uuid: 'A', children: [{ uuid: 'A1' }] }, { uuid: 'B' }]
		};
		expect([...folderParentsFromTree(tree)]).toEqual([
			['root', null],
			['A', 'root'],
			['A1', 'A'],
			['B', 'root']
		]);
	});

	it('is empty when the tree could not be loaded', () => {
		expect(folderParentsFromTree(null).size).toBe(0);
	});
});
