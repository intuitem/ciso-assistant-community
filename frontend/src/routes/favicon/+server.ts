import { BASE_API_URL } from '#lib/utils/constants.js';
import type { RequestHandler } from './$types';
import { readFileSync } from 'fs';
import path from 'path';
import { ensureEnterpriseEdition } from '#lib/utils/access-control.js';

const faviconPath = path.resolve(process.cwd(), 'src/lib/assets/favicon.ico');

const SECURITY_HEADERS = {
	'Content-Security-Policy': 'sandbox',
	'X-Content-Type-Options': 'nosniff'
};

export const GET: RequestHandler = async ({ fetch }) => {
	ensureEnterpriseEdition();
	try {
		const endpoint = `${BASE_API_URL}/client-settings/favicon/`;
		const res = await fetch(endpoint);

		if (!res.ok) {
			const fileBuffer = readFileSync(faviconPath);

			return new Response(fileBuffer, {
				headers: {
					...SECURITY_HEADERS,
					'Content-Type': 'image/x-icon'
				}
			});
		}

		const response = await res.json();
		const binaryData = Uint8Array.from(atob(response.data), (c) => c.charCodeAt(0));

		return new Response(binaryData, {
			headers: {
				...SECURITY_HEADERS,
				'Content-Type': response.mime_type
			}
		});
	} catch (error) {
		const fileBuffer = readFileSync(faviconPath);

		return new Response(fileBuffer, {
			headers: {
				...SECURITY_HEADERS,
				'Content-Type': 'image/x-icon'
			}
		});
	}
};
