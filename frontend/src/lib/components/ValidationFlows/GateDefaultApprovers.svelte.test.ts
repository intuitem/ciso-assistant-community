import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import GateDefaultApprovers from './GateDefaultApprovers.svelte';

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
vi.mock('#lib/components/Toast/stores.js', () => ({ getToastStore: () => ({ trigger: vi.fn() }) }));
// The pickers have tests of their own.
vi.mock('./ValidationStageEditor.svelte', () => ({ default: () => {} }));
vi.mock('#lib/components/Forms/FolderTreeSelect.svelte', () => ({ default: () => {} }));

const stagesOf = (user: string) => [
	{ name: '', mode: 'any' as const, approvers: [{ user, team: null }] }
];

const setup = (gate: object, answer = Response.json({ steps: [] })) => {
	const fetchMock = vi.fn<typeof fetch>(async () => answer);
	vi.stubGlobal('fetch', fetchMock);
	render(GateDefaultApprovers, {
		props: { endpoint: '/defaults', gate: { key: 'go', title: 'Go-live', ...gate } as any }
	});
	return fetchMock;
};
const save = () => fireEvent.click(screen.getByTestId('save-default-approvers'));

afterEach(() => vi.unstubAllGlobals());

it('sends the default and the exceptions', async () => {
	const fetchMock = setup({
		stages: stagesOf('ann'),
		domains: [{ folder: { id: 'd1' }, stages: stagesOf('bob') }]
	});
	await save();
	await waitFor(() => expect(fetchMock).toHaveBeenCalled());
	expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body))).toEqual({
		step: 'go',
		stages: stagesOf('ann'),
		domains: [{ folder: 'd1', stages: stagesOf('bob') }]
	});
});

it('lets the requester choose when no approver is set', async () => {
	const fetchMock = setup({ stages: [], domains: [] });
	await save();
	await waitFor(() => expect(fetchMock).toHaveBeenCalled());
	expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body)).stages).toEqual([]);
});

it('refuses an exception without approvers', async () => {
	const fetchMock = setup({ stages: stagesOf('ann'), domains: [] });
	await fireEvent.click(screen.getByTestId('add-exception'));
	await save();
	expect(screen.getByRole('alert').textContent).toBe('validationStageRequired');
	expect(fetchMock).not.toHaveBeenCalled();
});

it('says why saving was refused', async () => {
	setup(
		{ stages: stagesOf('ann'), domains: [] },
		Response.json({ stages: ['validationNobodyCanApprove'] }, { status: 400 })
	);
	await save();
	expect((await screen.findByRole('alert')).textContent).toBe('validationNobodyCanApprove');
});
