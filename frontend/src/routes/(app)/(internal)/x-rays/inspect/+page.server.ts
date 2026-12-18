import { BASE_API_URL, IS_ENTERPRISE } from '#lib/utils/constants.js';
import * as enterprise from '#enterprise/routes/(app)/(internal)/x-rays/inspect/+page.server.js';
import { m } from '#paraglide/messages.js';
import type { PageServerLoad } from './$types';

export const load = (async (event) => {
	// The enterprise edition shows the domain whiteboard here instead of the tree chart
	if (IS_ENTERPRISE) return enterprise.load(event);

	const { fetch, url } = event;
	const includeEnclaves = url.searchParams.get('include_enclaves') === 'true';
	const endpoint = `${BASE_API_URL}/folders/org_tree/?include_enclaves=${includeEnclaves ? 'true' : 'false'}`;

	const res = await fetch(endpoint);
	const data = await res.json();

	return { data, title: m.inspect(), includeEnclaves };
}) satisfies PageServerLoad;

export const actions = enterprise.actions;
