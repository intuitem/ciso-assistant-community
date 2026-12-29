import { fireEvent, render, waitFor } from '@testing-library/svelte';
import { flushSync } from 'svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';
import Inspector from './Inspector.svelte';

vi.hoisted(() => {
	window.matchMedia ??= ((query: string) => ({
		matches: false,
		media: query,
		onchange: null,
		addEventListener: () => {},
		removeEventListener: () => {},
		addListener: () => {},
		removeListener: () => {},
		dispatchEvent: () => false
	})) as typeof window.matchMedia;
});

// Registry order matters: an unset model select falls back to the first entry,
// so quick_form_response (first) is what an unseeded update_object form shows.
const UPDATABLE_MODELS = [
	{
		key: 'quick_form_response',
		fields: ['due_date', 'eta'],
		allowed_values: {},
		m2m_fields: {},
		operations: ['add', 'remove', 'set']
	},
	{
		key: 'applied_control',
		fields: ['status', 'eta'],
		allowed_values: {},
		m2m_fields: {},
		operations: ['add', 'remove', 'set']
	}
];

type ActionConfig = Record<string, unknown>;

function renderAction(action_config: ActionConfig): {
	actionConfig: () => ActionConfig;
	threw: unknown;
} {
	vi.stubGlobal(
		'fetch',
		vi.fn(async () => new Response('{}', { status: 200 }))
	);
	const selectedNode = $state({
		id: 'node-1',
		data: {
			domain: {
				type: 'action',
				label: '',
				action_config,
				input_mapping: {},
				output_mapping: {}
			}
		}
	});
	let threw: unknown = null;
	try {
		render(Inspector, {
			selectedNode,
			selectedEdge: null,
			variables: [],
			taskTemplates: [],
			subprocessCandidates: [],
			updatableModels: UPDATABLE_MODELS,
			workflowId: 'workflow-1',
			onChange: vi.fn()
		});
		flushSync();
	} catch (error) {
		threw = error;
	}
	return { actionConfig: () => selectedNode.data.domain.action_config, threw };
}

function actionTypeSelect(): HTMLSelectElement {
	const option = document.querySelector('select option[value="update_object"]');
	if (!option?.parentElement) throw new Error('action type select not rendered');
	return option.parentElement as HTMLSelectElement;
}

describe('Inspector action config', () => {
	afterEach(() => {
		vi.unstubAllGlobals();
	});

	it('does not crash when an imported update_object node has no fields yet', () => {
		// An import or the API can author a bare {type: 'update_object'}; the
		// template reads action_config.fields, which $effect.pre must seed first.
		const { threw, actionConfig } = renderAction({ type: 'update_object' });

		expect(threw).toBeNull();
		expect(actionConfig()).toMatchObject({ model: 'applied_control', fields: {}, m2m: {} });
	});

	it('seeds the defaults, without crashing, when the type is switched by hand', async () => {
		const { actionConfig } = renderAction({ type: 'log', message: '' });
		const select = actionTypeSelect();
		// A real pick runs the microtask queue between the select's own listeners
		// and the delegated ones; dispatchEvent does not, so flush there by hand.
		const renderErrors: unknown[] = [];
		select.addEventListener('change', () => {
			try {
				flushSync();
			} catch (error) {
				renderErrors.push(error);
			}
		});

		await fireEvent.change(select, { target: { value: 'update_object' } });

		expect(renderErrors).toEqual([]);
		expect(actionConfig()).toMatchObject({
			type: 'update_object',
			model: 'applied_control',
			fields: {},
			m2m: {}
		});
	});

	it('drops the previous type keys when the type is switched', async () => {
		const { actionConfig } = renderAction({
			type: 'http_request',
			url: 'https://example.test',
			method: 'POST'
		});
		await fireEvent.change(actionTypeSelect(), { target: { value: 'log' } });

		const config = actionConfig();
		expect(config).not.toHaveProperty('url');
		expect(config).not.toHaveProperty('method');
		expect(config).toMatchObject({ type: 'log', message: '' });
	});
});

describe('Inspector request_approval', () => {
	it('opening a step keeps approvers its author cannot pick or see', async () => {
		const LOST_ROLE = '11111111-1111-4111-8111-111111111111';
		const INVISIBLE = '22222222-2222-4222-8222-222222222222';
		const stages = [
			{
				name: '',
				mode: 'any',
				approvers: [{ user: LOST_ROLE }, { user: INVISIBLE }]
			}
		];
		const selectedNode = $state({
			id: 'node-1',
			data: {
				domain: {
					type: 'action',
					label: '',
					action_config: { type: 'request_approval', stages, objects: [] },
					input_mapping: {},
					output_mapping: {}
				}
			}
		});
		vi.stubGlobal(
			'fetch',
			vi.fn(async (input: RequestInfo | URL) => {
				const url = new URL(String(input), 'http://localhost');
				const known =
					url.pathname === '/users' &&
					!url.searchParams.has('is_approver') &&
					url.searchParams.get('id')?.includes(LOST_ROLE);
				const results = known ? [{ id: LOST_ROLE, email: 'lost@role.test' }] : [];
				return Response.json({ count: results.length, next: null, results });
			})
		);
		const onChange = vi.fn();
		const { container } = render(Inspector, {
			selectedNode,
			selectedEdge: null,
			variables: [],
			taskTemplates: [],
			subprocessCandidates: [],
			updatableModels: UPDATABLE_MODELS,
			workflowId: 'workflow-1',
			onChange
		});

		await waitFor(() => expect(container.textContent).toContain('lost@role.test'));
		await waitFor(() =>
			expect(container.querySelector('[data-testid$="-hidden-links"]')).not.toBeNull()
		);
		expect(selectedNode.data.domain.action_config.stages[0].approvers).toEqual([
			{ user: LOST_ROLE },
			{ user: INVISIBLE }
		]);
		expect(onChange).not.toHaveBeenCalled();
	});
});
