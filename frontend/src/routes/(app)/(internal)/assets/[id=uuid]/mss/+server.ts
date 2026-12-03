import { BASE_API_URL } from '#lib/utils/constants.js';
import type { RequestHandler } from './$types';

const relay = async (res: Response) =>
	Response.json(await res.json().catch(() => ({})), { status: res.status });

// The asset's MSS link; `?services=<configuration>` lists that account's services.
export const GET: RequestHandler = async ({ fetch, params, url }) => {
	const configuration = url.searchParams.get('services');
	if (configuration) {
		return relay(
			await fetch(
				`${BASE_API_URL}/integrations/configs/${encodeURIComponent(configuration)}/remote-objects/?model_key=asset&limit=100`
			)
		);
	}
	return relay(await fetch(`${BASE_API_URL}/integrations/mss/assets/${params.id}/`));
};

export const POST: RequestHandler = async ({ fetch, params, request }) => {
	const { configuration, service_id } = await request.json();
	return relay(
		await fetch(`${BASE_API_URL}/integrations/mss/assets/${params.id}/`, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ configuration, service_id })
		})
	);
};

export const DELETE: RequestHandler = async ({ fetch, params }) => {
	const res = await fetch(`${BASE_API_URL}/integrations/mss/assets/${params.id}/`, {
		method: 'DELETE'
	});
	return new Response(null, { status: res.status });
};
