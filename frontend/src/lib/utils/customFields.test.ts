import { describe, expect, it } from 'vitest';
import { flattenCustomFields, type CustomFieldDef } from './customFields';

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

describe('flattenCustomFields', () => {
	it('prefixes keys and keeps values when no definition is known', () => {
		expect(flattenCustomFields({ vendor: 'acme', seats: 3, active: false })).toEqual({
			cf__vendor: 'acme',
			cf__seats: 3,
			cf__active: false
		});
	});

	it('shows the label of a choice value', () => {
		expect(flattenCustomFields({ review_state: 'in_review' }, [def({})])).toEqual({
			cf__review_state: 'In review'
		});
	});

	it('shows the labels of multiple-choice values', () => {
		const tags = def({ key: 'tags', field_type: 'multi_choice' });
		expect(flattenCustomFields({ tags: ['done', 'in_review'] }, [tags])).toEqual({
			cf__tags: ['Done', 'In review']
		});
	});

	it('keeps a value that matches no choice', () => {
		expect(flattenCustomFields({ review_state: 'retired' }, [def({})])).toEqual({
			cf__review_state: 'retired'
		});
	});

	it('does not relabel a text field that shares a choice value', () => {
		const text = def({ key: 'note', field_type: 'text', choices: [] });
		expect(flattenCustomFields({ note: 'done' }, [text, def({})])).toEqual({ cf__note: 'done' });
	});

	it('looks a key up across the domains that define it', () => {
		const other = def({ id: 'other', choices: [{ value: 'blocked', label_localized: 'Blocked' }] });
		expect(flattenCustomFields({ review_state: 'blocked' }, [def({}), other])).toEqual({
			cf__review_state: 'Blocked'
		});
	});
});
