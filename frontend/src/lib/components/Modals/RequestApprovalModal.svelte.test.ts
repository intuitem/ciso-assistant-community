import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import RequestApprovalModal from './RequestApprovalModal.svelte';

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
	return { getModalStore: () => ({ ...writable([{}]) }) };
});
// The pickers have tests of their own.
vi.mock('#lib/components/ValidationFlows/ValidationStageEditor.svelte', () => ({
	default: () => {}
}));

const setup = (
	suggested: object | null,
	answer = new Response('{}'),
	defaultApprovers: object[] = []
) => {
	const fetchMock = vi.fn<typeof fetch>(async (url) =>
		String(url) === '/ask' ? answer : Response.json({ without_access: [] })
	);
	vi.stubGlobal('fetch', fetchMock);
	const onSuccess = vi.fn();
	render(RequestApprovalModal, {
		props: {
			parent: { onClose: vi.fn() },
			endpoint: '/ask',
			stepId: 'gate',
			stepTitle: 'Go-live',
			preview: {
				default_approvers: defaultApprovers,
				suggested_approver: suggested,
				open_steps: [],
				linked_work: [
					{ type: 'assets', id: 'shop', str: 'Shop' },
					{ type: 'evidences', id: 'report', str: 'Report' }
				],
				hidden_work: 0,
				not_covered: [],
				not_covered_hidden: 0
			} as any,
			onSuccess
		}
	});
	const sent = () => fetchMock.mock.calls.filter(([url]) => url === '/ask');
	return { sent, onSuccess, fetchMock };
};

afterEach(() => vi.unstubAllGlobals());

it('sends what is left once work is unticked', async () => {
	const { sent, onSuccess } = setup({ type: 'user', id: 'ann' });
	await fireEvent.click(screen.getByTestId('request-approval-more'));
	await fireEvent.click(screen.getByLabelText(/Shop/));
	await fireEvent.click(screen.getByTestId('request-approval-send'));
	await waitFor(() => expect(onSuccess).toHaveBeenCalled());
	expect(JSON.parse(String(sent()[0][1]?.body))).toEqual({
		stages: [{ name: '', mode: 'any', approvers: [{ user: 'ann', team: null }] }],
		request_notes: '',
		assets: [],
		evidences: ['report']
	});
});

it('needs an approver', async () => {
	const { sent } = setup(null);
	await fireEvent.click(screen.getByTestId('request-approval-send'));
	expect(sent()).toHaveLength(0);
	expect(screen.getByText('validationStageRequired')).toBeTruthy();
});

it('keeps the dialog open and says why the request was refused', async () => {
	const refusal = Response.json({ stages: ['validationNobodyCanApprove'] }, { status: 400 });
	const { onSuccess } = setup({ type: 'team', id: 'sec' }, refusal);
	await fireEvent.click(screen.getByTestId('request-approval-send'));
	expect((await screen.findByRole('alert')).textContent).toContain('validationNobodyCanApprove');
	expect(onSuccess).not.toHaveBeenCalled();
});

it('shows the approvers set by an administrator and does not send any', async () => {
	const { sent, onSuccess, fetchMock } = setup(null, undefined, [
		{ name: '', mode: 'any', approvers: ['Central security'] }
	]);
	expect(screen.getByTestId('fixed-approvers').textContent).toContain('Central security');
	await waitFor(() =>
		expect(
			fetchMock.mock.calls.some(([, init]) => String(init?.body).includes('"step":"gate"'))
		).toBe(true)
	);
	await fireEvent.click(screen.getByTestId('request-approval-send'));
	await waitFor(() => expect(onSuccess).toHaveBeenCalled());
	expect(JSON.parse(String(sent()[0][1]?.body))).not.toHaveProperty('stages');
});
