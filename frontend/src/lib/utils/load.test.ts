import { describe, expect, it } from 'vitest';
import { DATE_FIELDS_TO_FORMAT } from './constants';
import { getModelInfo } from './crud';
import { loadDetail } from './load';

const ID = '0a1b2c3d-0000-4000-8000-000000000001';

async function titleOf(data: Record<string, unknown>) {
	const event = { fetch: async () => Response.json({ id: ID, ...data }) };
	const detail = await loadDetail({ event, model: getModelInfo('commitments'), id: ID } as any);
	return detail.title;
}

describe('a commitment', () => {
	it('goes by the object it is about', async () => {
		expect(await titleOf({ target: { id: 'x', str: 'Rotate the keys' } })).toBe('Rotate the keys');
	});

	it('falls back to its id', async () => {
		expect(await titleOf({ target: null })).toBe(ID);
	});

	it('shows its dates as dates', () => {
		expect(DATE_FIELDS_TO_FORMAT).toEqual(
			expect.arrayContaining(['committed_at', 'committed_eta'])
		);
	});
});
