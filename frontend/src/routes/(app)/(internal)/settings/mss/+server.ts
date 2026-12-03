import { BASE_API_URL } from '#lib/utils/constants.js';
import type { RequestHandler } from './$types';

const API = `${BASE_API_URL}/integrations`;

async function current(fetch: typeof globalThis.fetch) {
	const res = await fetch(`${API}/configs/?provider__name=mss`);
	const body = res.ok ? await res.json() : { results: [] };
	return (body.results ?? [])[0] ?? null;
}

// The MonServiceSécurisé account: its address and whether a key is stored (never the key).
export const GET: RequestHandler = async ({ fetch }) => {
	const config = await current(fetch);
	return Response.json({
		configuration: config && {
			id: config.id,
			api_url: config.credentials?.api_url ?? '',
			has_api_token: !!config.has_api_token
		}
	});
};

// Save the account (a blank key keeps the stored one), then test it.
export const POST: RequestHandler = async ({ fetch, request }) => {
	const { api_url, api_token } = await request.json();
	const credentials: Record<string, string> = {};
	if (api_url) credentials.api_url = api_url;
	if (api_token) credentials.api_token = api_token;
	const config = await current(fetch);
	let res: Response;
	if (config) {
		res = await fetch(`${API}/configs/${config.id}/`, {
			method: 'PATCH',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ credentials })
		});
	} else {
		const [providers, folders] = await Promise.all([
			fetch(`${API}/providers/`).then((r) => (r.ok ? r.json() : [])),
			fetch(`${BASE_API_URL}/folders/?content_type=GL`).then((r) => (r.ok ? r.json() : {}))
		]);
		const provider = (providers.results ?? providers).find((p: any) => p.name === 'mss');
		const root = (folders.results ?? [])[0];
		if (!provider || !root) return Response.json({ error: 'mssUnavailable' }, { status: 400 });
		res = await fetch(`${API}/configs/`, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({
				provider_id: provider.id,
				folder_id: root.id,
				credentials,
				settings: {},
				is_active: true
			})
		});
	}
	if (!res.ok) return Response.json({ error: 'invalidConfiguration' }, { status: res.status });
	const saved = await res.json();
	const test = await fetch(`${API}/configs/${saved.id}/test-connection/`, { method: 'POST' });
	return Response.json({ saved: true, connected: test.ok }, { status: 200 });
};
