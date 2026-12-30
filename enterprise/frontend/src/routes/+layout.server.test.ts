import { describe, expect, it, vi } from 'vitest';
import { load } from './+layout.server';

// On an unmatched route (404) the server hook sets only locals.featureFlags and
// returns early, so locals.getUser is absent. The layout load must not 500.
describe('enterprise root layout load on a 404 route', () => {
	it('resolves when locals.getUser is absent', async () => {
		const event = {
			fetch: vi.fn(async () => ({
				ok: true,
				json: async () => ({ name: 'Acme', logo: '', favicon: '' })
			})),
			locals: { featureFlags: {} },
			url: new URL('http://localhost/does-not-exist'),
			untrack: (fn: () => unknown) => fn()
		};
		const data = await load(event as unknown as Parameters<typeof load>[0]);
		expect(data.clientSettings).toBeDefined();
	});
});
