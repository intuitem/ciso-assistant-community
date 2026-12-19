import { beforeEach, expect, it, vi } from 'vitest';
import { setFlash } from 'sveltekit-flash-message/server';
import { load } from './+page.server';

// $lib/server/logger reads $app/env/private, a SvelteKit virtual module
// vitest cannot resolve.
vi.mock('#lib/server/logger.js', () => ({ logger: { error: () => {} } }));
vi.mock('#paraglide/messages.js', () => ({ m: { failedSSO: () => 'failedSSO' } }));
vi.mock('sveltekit-flash-message/server', () => ({ setFlash: vi.fn() }));

type LoadEvent = Parameters<typeof load>[0];

function callback(currentUser: number | 'unreachable') {
	const fetch = vi.fn(async (input: string) => {
		if (input.endsWith('/iam/session-token/')) return Response.json({ token: 'allauth-token' });
		if (currentUser === 'unreachable') throw new TypeError('fetch failed');
		return new Response(null, { status: currentUser });
	});
	const cookies = {
		get: vi.fn((name: string) => (name === 'token' ? 'app-token' : undefined)),
		set: vi.fn(),
		delete: vi.fn()
	};
	const event = {
		fetch,
		cookies,
		locals: { getUser: async () => null },
		url: new URL('https://ciso.example.com/sso/authenticate?next=/analytics')
	};
	return { cookies, result: load(event as unknown as LoadEvent) };
}

beforeEach(() => {
	vi.mocked(setFlash).mockClear();
});

it('sends an accepted session to the requested page', async () => {
	const { cookies, result } = callback(200);
	await expect(result).rejects.toMatchObject({ status: 302, location: '/analytics' });
	expect(cookies.set).toHaveBeenCalledWith(
		'allauth_session_token',
		'allauth-token',
		expect.anything()
	);
	expect(cookies.delete).not.toHaveBeenCalled();
	expect(setFlash).not.toHaveBeenCalled();
});

// With the automatic SSO redirect, sending a refused session on to the requested
// page would bring it back to the login page with `next` and start SSO again.
it.each([401, 500, 'unreachable'] as const)(
	'stops on the login form when the session is refused (%s)',
	async (currentUser) => {
		const { cookies, result } = callback(currentUser);
		await expect(result).rejects.toMatchObject({ status: 302, location: '/login' });
		expect(cookies.delete).toHaveBeenCalledWith('token', { path: '/' });
		expect(cookies.set).not.toHaveBeenCalled();
		expect(setFlash).toHaveBeenCalledWith(expect.objectContaining({ type: 'error' }), cookies);
	}
);
