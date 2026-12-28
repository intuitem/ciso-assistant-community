import { render, waitFor } from '@testing-library/svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';
import AssessmentLaunchModal from './AssessmentLaunchModal.svelte';

// The generated translations are tens of MB: every message echoes its key instead.
vi.mock('#paraglide/messages.js', () => {
	const messages: object = new Proxy(
		{},
		{
			has: (_, key) => typeof key === 'string' && key !== 'then',
			get: (_, key) => {
				if (typeof key !== 'string' || key === 'then') return undefined;
				return key === 'm' ? messages : () => key;
			}
		}
	);
	return messages;
});

vi.mock('./stores', async () => {
	const { writable } = await import('svelte/store');
	return { getModalStore: () => ({ ...writable([{}]), close: vi.fn() }) };
});
vi.mock('#lib/utils/breadcrumbs.js', () => ({ gotoOrLoad: vi.fn() }));

function stubOrgTree() {
	const tree = { name: 'Global', uuid: 'g', content_type: 'GL', children: [] };
	const fetchMock = vi.fn<typeof fetch>(
		async () => ({ ok: true, json: async () => tree }) as Response
	);
	vi.stubGlobal('fetch', fetchMock);
	return fetchMock;
}

describe('AssessmentLaunchModal', () => {
	afterEach(() => vi.unstubAllGlobals());

	it.each(['add_quickformresponse', 'add_complianceassessment'])(
		'offers the domains where the user holds %s',
		async (writePermission) => {
			const fetchMock = stubOrgTree();
			render(AssessmentLaunchModal, {
				props: { parent: {}, item: 'tile', showDomain: true, writePermission }
			});
			await waitFor(() => expect(fetchMock).toHaveBeenCalled());
			const url = new URL(String(fetchMock.mock.calls[0][0]), 'http://localhost');
			expect(url.pathname).toBe('/folders/org_tree/');
			expect(url.searchParams.get('write_perm')).toBe(writePermission);
		}
	);
});
