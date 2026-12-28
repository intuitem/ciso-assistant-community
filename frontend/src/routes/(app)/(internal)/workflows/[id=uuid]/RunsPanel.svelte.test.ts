import { flushSync, mount, unmount } from 'svelte';
import { afterEach, expect, it, vi } from 'vitest';

const state = vi.hoisted(() => ({ page: { data: {} as any }, trigger: vi.fn() }));
vi.mock('$app/state', () => state);
vi.mock('#lib/components/Modals/stores.js', () => ({
	getModalStore: () => ({ trigger: state.trigger })
}));

import RunsPanel from './RunsPanel.svelte';

const run = {
	id: 'run',
	status: 'active',
	created_at: new Date().toISOString(),
	folder: { id: 'domain', str: 'Domain' },
	active_nodes: [
		{ label: 'Ask', status: 'waiting', token: 'token', approval: { id: 'flow', ref_id: 'VAL.1' } }
	]
};

afterEach(() => vi.unstubAllGlobals());

it.each([
	['change_workflowtoken', true],
	['view_workflowtoken', false]
])('with %s, the stop button shows: %s', async (codename, shown) => {
	state.page.data = {
		user: { domain_permissions: { domain: 0 }, permission_sets: [[codename]] }
	};
	vi.stubGlobal(
		'fetch',
		vi.fn(async () => Response.json({ results: [run], count: 1 }))
	);
	const panel = mount(RunsPanel, { target: document.body, props: { workflowId: 'workflow' } });
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('[data-testid="waiting-approval"]')).not.toBeNull();
	});
	expect(document.querySelector('[data-testid="stop-run"]') !== null).toBe(shown);
	await unmount(panel);
});

it('tells when the stop request does not reach the server', async () => {
	state.page.data = {
		user: { domain_permissions: { domain: 0 }, permission_sets: [['change_workflowtoken']] }
	};
	vi.stubGlobal(
		'fetch',
		vi.fn(async (_url: string, init: RequestInit) => {
			if (String(init.body).includes('"token"')) throw new TypeError('offline');
			return Response.json({ results: [run], count: 1 });
		})
	);
	const panel = mount(RunsPanel, { target: document.body, props: { workflowId: 'workflow' } });
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('[data-testid="stop-run"]')).not.toBeNull();
	});
	document.querySelector<HTMLButtonElement>('[data-testid="stop-run"]')?.click();
	await state.trigger.mock.lastCall?.[0].response(true);
	flushSync();
	expect(document.querySelector('[role="alert"]')).not.toBeNull();
	await unmount(panel);
});
