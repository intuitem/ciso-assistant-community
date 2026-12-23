import { BASE_API_URL } from '#lib/utils/constants.js';
import { toLocale } from '#paraglide/runtime.js';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async ({ fetch, request }) => {
	const endpoint = `${BASE_API_URL}/user-preferences/`;
	const req = await fetch(endpoint);
	const status = await req.status;
	const responseData = await req.json();

	return new Response(JSON.stringify(responseData), {
		status: status,
		headers: {
			'Content-Type': 'application/json'
		}
	});
};

export const PATCH: RequestHandler = async ({ fetch, request, cookies }) => {
	const newPreferences = await request.text();
	const requestInitOptions: RequestInit = {
		method: 'PATCH',
		body: newPreferences
	};

	const endpoint = `${BASE_API_URL}/user-preferences/`;
	const req = await fetch(endpoint, requestInitOptions);
	const status = await req.status;
	const responseData = await req.text();

	const lang = req.ok ? toLocale(JSON.parse(newPreferences || '{}')?.lang) : undefined;
	if (lang) {
		cookies.set('CISO_LOCALE', lang, { httpOnly: false, sameSite: 'lax', path: '/', secure: true });
	}

	return new Response(responseData, {
		status: status,
		headers: {
			'Content-Type': 'application/json'
		}
	});
};
