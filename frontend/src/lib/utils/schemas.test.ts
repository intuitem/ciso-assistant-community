import { describe, expect, it } from 'vitest';
import { TerminologySchema } from './schemas';

describe('TerminologySchema', () => {
	// Builtin metric units store {name: ...} per language; refusing them made their edit form unsavable.
	it.each([{ fr: 'client' }, { fr: { name: 'nombre' } }])(
		'accepts translations %j',
		(translations) => {
			const base = { name: 'count', field_path: 'metric.unit', is_visible: true };
			expect(TerminologySchema.safeParse({ ...base, translations }).success).toBe(true);
		}
	);
});
