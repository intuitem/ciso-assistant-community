import { describe, expect, it } from 'vitest';
import { contentKey, countIncompleteTiles, tileMissingField } from './tile-validation';

describe('contentKey', () => {
	const stored = [{ title: 'Docs', items: [{ title: 'ISO', kind: 'x', target: {} }] }];
	const withTarget = (target: object, title = 'ISO') => [
		{ title: 'Docs', items: [{ id: 'new', title, kind: 'x', target }] }
	];

	it('ignores the defaults an opened item fills in', () => {
		expect(
			contentKey(
				withTarget({ dest: 'link', mode: 'full', snapshot: '', user_names: false, reviewers: [] })
			)
		).toBe(contentKey(stored));
	});

	it('sees edits, removals and moves', () => {
		expect(contentKey(withTarget({ dest: 'document' }))).not.toBe(contentKey(stored));
		expect(contentKey(withTarget({}, ''))).not.toBe(contentKey(stored));
		expect(contentKey([{ title: 'Docs', items: [] }])).not.toBe(contentKey(stored));
		expect(contentKey([{ title: 'B' }, { title: 'A' }])).not.toBe(
			contentKey([{ title: 'A' }, { title: 'B' }])
		);
	});
});

describe('tileMissingField', () => {
	it('asks for a title, except where the framework names the item', () => {
		expect(tileMissingField({ kind: 'external', target: { url: 'https://a' } })).not.toBeNull();
		expect(tileMissingField({ kind: 'framework', target: { snapshot: 'a' } })).toBeNull();
	});

	it('asks for the paragraphs of a text, not for its title', () => {
		expect(tileMissingField({ kind: 'text', description: 'We care.' })).toBeNull();
		expect(tileMissingField({ kind: 'text', title: 'Approach', description: ' ' })).not.toBeNull();
	});

	it('counts what is left to complete', () => {
		const done = { kind: 'question', title: 'Q', description: 'A' };
		expect(countIncompleteTiles([{ items: [done, { ...done, description: ' ' }] }, {}])).toBe(1);
	});
});
