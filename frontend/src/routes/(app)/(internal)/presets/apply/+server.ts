import { BASE_API_URL } from '#lib/utils/constants.js';
import type { RequestHandler } from './$types';

export const POST: RequestHandler = async ({ request, fetch }) => {
	const body = await request.json();
	const {
		preset_id,
		folder_name,
		folder_id,
		create_objects,
		apply_feature_flags,
		keep_enabled_modules
	} = body;

	const headers: Record<string, string> = { 'Content-Type': 'application/json' };
	const acceptLanguage = request.headers.get('Accept-Language');
	if (acceptLanguage) {
		headers['Accept-Language'] = acceptLanguage;
	}

	const response = await fetch(`${BASE_API_URL}/presets/${preset_id}/apply/`, {
		method: 'POST',
		headers,
		body: JSON.stringify({
			folder_name,
			folder_id,
			create_objects,
			apply_feature_flags,
			keep_enabled_modules
		})
	});

	if (!response.ok) {
		const error = await response.json().catch(() => ({ error: 'Failed to apply preset' }));
		return Response.json(error, { status: response.status });
	}

	const result = await response.json();
	return Response.json(result, { status: 201 });
};
