import { describe, expect, it, vi } from 'vitest';
import { load } from './+page.server';

async function requestedUrls(featureflags: Record<string, boolean>): Promise<string[]> {
	const fetch = vi.fn(
		async (url: string) =>
			new Response(
				JSON.stringify(
					url.includes('/folders/my_assignments/') ? { actor_ids: ['me', 'my-team'] } : { count: 1 }
				)
			)
	);
	const result = (await load({
		fetch,
		parent: async () => ({ user: { id: 'u1' }, featureflags }),
		url: new URL('http://localhost/my-assignments?include_teams=true')
	} as unknown as Parameters<typeof load>[0])) as { stream: { counts: Promise<unknown> } };
	await result.stream.counts;
	return fetch.mock.calls.map(([url]) => url);
}

describe('my assignments: quick form responses', () => {
	it('counts the responses awaiting a decision from the person or their teams', async () => {
		const urls = await requestedUrls({ quick_forms: true });
		const url = urls.find((u) => u.includes('/quick-form-responses'));
		const params = new URL(url ?? '', 'http://localhost').searchParams;
		expect(params.getAll('reviewers')).toEqual(['me', 'my-team']);
		expect(params.getAll('status')).toEqual(['submitted', 'in_review']);
	});

	it('asks for none when quick forms are off', async () => {
		const urls = await requestedUrls({ quick_forms: false });
		expect(urls.some((u) => u.includes('/tasks') || u.includes('/task-templates'))).toBe(true);
		expect(urls.some((u) => u.includes('/quick-form-responses'))).toBe(false);
	});
});
