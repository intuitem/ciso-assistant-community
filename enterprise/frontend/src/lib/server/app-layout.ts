import { logger } from '#lib/server/logger.js';
import { BASE_API_URL } from '#lib/utils/constants.js';

type Fetch = typeof globalThis.fetch;

interface OrgTree {
	name: string;
	uuid: string | null;
	viewable?: boolean;
	children?: unknown[];
}

/** Accessible folder tree for the Focus Mode selector. */
export async function loadFocusModeTree(fetch: Fetch): Promise<OrgTree | null> {
	try {
		const treeRes = await fetch(
			`${BASE_API_URL}/folders/org_tree/?include_perimeters=false&no_focus=true`
		);
		if (treeRes.ok) return await treeRes.json();
	} catch (error) {
		logger.error('Failed to fetch folder tree for focus mode', { error });
	}
	return null;
}

export async function loadLicenseStatus(fetch: Fetch): Promise<Record<string, any>> {
	try {
		const licenseRes = await fetch(`${BASE_API_URL}/license-status/`);
		if (licenseRes.ok) return await licenseRes.json();
		logger.error('Failed to fetch license status', {
			status: licenseRes.status,
			statusText: licenseRes.statusText
		});
	} catch (error) {
		logger.error('Error fetching license status', { error });
	}
	return {};
}
