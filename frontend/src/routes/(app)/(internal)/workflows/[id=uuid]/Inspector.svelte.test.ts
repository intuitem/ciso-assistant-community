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

interface SelectedNode {
	id: string;
	data: {
		domain: {
			type: string;
			label: string;
			action_config: ActionConfig;
			input_mapping: Record<string, unknown>;
			output_mapping: Record<string, unknown>;
		};
	};
}

function renderAction(
	action_config: ActionConfig,
	extra: Record<string, unknown> = {}
): {
	actionConfig: () => ActionConfig;
	selectedNode: SelectedNode;
	rerender: (props: Record<string, unknown>) => Promise<void>;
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
	let rerender = async (_props: Record<string, unknown>) => {};
	try {
		const result = render(Inspector, {
			selectedNode,
			selectedEdge: null,
			variables: [],
			taskTemplates: [],
			subprocessCandidates: [],
			updatableModels: UPDATABLE_MODELS,
			workflowId: 'workflow-1',
			onChange: vi.fn(),
			...extra
		});
		rerender = result.rerender;
		flushSync();
	} catch (error) {
		threw = error;
	}
	return {
		actionConfig: () => selectedNode.data.domain.action_config,
		selectedNode,
		rerender,
		threw
	};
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

describe('Inspector create_object folder picker', () => {
	// Paths omit the folder itself and Global: a top-level domain is [] too.
	const FOLDERS = [
		{ id: 'root', name: 'Global', path: [] },
		{ id: 'top', name: 'Top domain', path: [] },
		{ id: 'workflow', name: 'Workflow domain', path: [{ id: 'top', str: 'Top domain' }] },
		{
			id: 'child',
			name: 'Child domain',
			path: [
				{ id: 'top', str: 'Top domain' },
				{ id: 'workflow', str: 'Workflow domain' }
			]
		},
		{ id: 'other', name: 'Other domain', path: [] }
	];

	it('only offers folders in the workflow subtree', () => {
		renderAction(
			{ type: 'create_object', model: 'entity', folder: '', fields: { name: '' } },
			{
				creatableModels: [{ key: 'entity', fields: ['name'], fk_fields: {}, params: {} }],
				fkOptions: { folders: FOLDERS },
				workflowFolderId: 'workflow',
				rootFolderId: 'root'
			}
		);

		const values = Array.from(document.querySelectorAll('option')).map((option) => option.value);
		expect(values).toContain('workflow');
		expect(values).toContain('child');
		expect(values).not.toContain('root');
		expect(values).not.toContain('top');
		expect(values).not.toContain('other');
	});

	it('offers every folder when the workflow sits in Global', () => {
		renderAction(
			{ type: 'create_object', model: 'entity', folder: '', fields: { name: '' } },
			{
				creatableModels: [{ key: 'entity', fields: ['name'], fk_fields: {}, params: {} }],
				fkOptions: { folders: FOLDERS },
				workflowFolderId: 'root',
				rootFolderId: 'root'
			}
		);

		const values = Array.from(document.querySelectorAll('option')).map((option) => option.value);
		expect(values).toContain('root');
		expect(values).toContain('top');
		expect(values).toContain('workflow');
		expect(values).toContain('child');
		expect(values).toContain('other');
	});

	it('offers a top-level domain and its subfolders without mistaking it for Global', () => {
		renderAction(
			{ type: 'create_object', model: 'entity', folder: '', fields: { name: '' } },
			{
				creatableModels: [{ key: 'entity', fields: ['name'], fk_fields: {}, params: {} }],
				fkOptions: { folders: FOLDERS },
				workflowFolderId: 'top',
				rootFolderId: 'root'
			}
		);

		const values = Array.from(document.querySelectorAll('option')).map((option) => option.value);
		expect(values).toContain('top');
		expect(values).toContain('workflow');
		expect(values).toContain('child');
		expect(values).not.toContain('root');
		expect(values).not.toContain('other');
	});

	it('limits the folders when the root folder is unknown', () => {
		renderAction(
			{ type: 'create_object', model: 'entity', folder: '', fields: { name: '' } },
			{
				creatableModels: [{ key: 'entity', fields: ['name'], fk_fields: {}, params: {} }],
				fkOptions: { folders: FOLDERS },
				workflowFolderId: 'root'
			}
		);

		const values = Array.from(document.querySelectorAll('option')).map((option) => option.value);
		expect(values).toContain('root');
		expect(values).not.toContain('top');
		expect(values).not.toContain('workflow');
		expect(values).not.toContain('other');
	});

	it('hides the folder picker for models taking their folder from a parent', () => {
		renderAction(
			{ type: 'create_object', model: 'risk_scenario', folder: '', fields: { name: '' } },
			{
				creatableModels: [
					{
						key: 'risk_scenario',
						fields: ['name'],
						fk_fields: {},
						params: {},
						folder_from: 'risk_assessment'
					}
				],
				fkOptions: { folders: FOLDERS },
				workflowFolderId: 'workflow',
				rootFolderId: 'root'
			}
		);

		const values = Array.from(document.querySelectorAll('option')).map((option) => option.value);
		expect(values).not.toContain('workflow');
		expect(values).not.toContain('child');
	});

	it('keeps an already saved folder outside the subtree selectable on open', () => {
		const { actionConfig } = renderAction(
			{ type: 'create_object', model: 'entity', folder: 'other', fields: { name: '' } },
			{
				creatableModels: [{ key: 'entity', fields: ['name'], fk_fields: {}, params: {} }],
				fkOptions: { folders: FOLDERS },
				workflowFolderId: 'workflow',
				rootFolderId: 'root'
			}
		);

		const selects = Array.from(document.querySelectorAll('select')) as HTMLSelectElement[];
		const folderSelect = selects.find((select) =>
			Array.from(select.options).some((option) => option.value === 'other')
		);
		expect(folderSelect?.value).toBe('other');
		expect(actionConfig().folder).toBe('other');
	});

	it('keeps an already saved folder selectable for upsert_objects', () => {
		const { actionConfig } = renderAction(
			{ type: 'upsert_objects', model: 'entity', folder: 'other', items: '', fields: {} },
			{
				creatableModels: [
					{ key: 'entity', fields: ['name'], fk_fields: {}, params: {}, upsert: true }
				],
				fkOptions: { folders: FOLDERS },
				workflowFolderId: 'workflow',
				rootFolderId: 'root'
			}
		);

		const selects = Array.from(document.querySelectorAll('select')) as HTMLSelectElement[];
		const folderSelect = selects.find((select) =>
			Array.from(select.options).some((option) => option.value === 'other')
		);
		expect(folderSelect?.value).toBe('other');
		expect(actionConfig().folder).toBe('other');
	});

	it('keeps all folder options in an existing selector', () => {
		renderAction(
			{ type: 'provision_folder', name: '', parent: 'other' },
			{
				fkOptions: { folders: FOLDERS },
				workflowFolderId: 'workflow',
				rootFolderId: 'root'
			}
		);

		const values = Array.from(document.querySelectorAll('option')).map((option) => option.value);
		expect(values).toContain('root');
		expect(values).toContain('workflow');
		expect(values).toContain('child');
		expect(values).toContain('other');
	});
});

const ANSWERS_MODEL = {
	key: 'quick_form_response',
	fields: ['name', 'description', 'due_date'],
	fk_fields: {},
	params: {
		quick_form: 'quick-forms',
		subject: null,
		answers: null,
		respondents: null,
		reviewers: null
	},
	required_params: ['quick_form'],
	required_fields: [],
	allowed_values: {},
	upsert: false,
	folder_from: null,
	match_on: []
};

function renderAnswers(answers: Record<string, unknown>) {
	return renderAction(
		{
			type: 'create_object',
			model: 'quick_form_response',
			folder: '',
			fields: {
				quick_form: 'urn:my-form:quick_form:review',
				answers
			},
			upsert: false
		},
		{ creatableModels: [ANSWERS_MODEL] }
	);
}

function answersTextarea(): HTMLTextAreaElement {
	const textarea = document.querySelector('textarea[placeholder*="urn:question"]');
	if (!textarea) throw new Error('answers textarea not rendered');
	return textarea as HTMLTextAreaElement;
}

describe('Inspector create_object answers', () => {
	it('edits and reads back the answers table without losing templates', async () => {
		const { actionConfig } = renderAnswers({
			'urn:my-form:question:notes': '{{payload.note}}'
		});
		const textarea = answersTextarea();
		expect(textarea.value).toContain('"urn:my-form:question:notes": "{{payload.note}}"');
		await fireEvent.input(textarea, {
			target: {
				value: JSON.stringify({
					'urn:my-form:question:notes': 'Updated {{payload.note}}',
					'urn:my-form:question:risk': 'urn:my-form:choice:high'
				})
			}
		});
		expect(actionConfig().fields).toMatchObject({
			answers: {
				'urn:my-form:question:notes': 'Updated {{payload.note}}',
				'urn:my-form:question:risk': 'urn:my-form:choice:high'
			}
		});
	});

	it('keeps the last valid table and flags invalid JSON', async () => {
		const { actionConfig } = renderAnswers({
			'urn:my-form:question:notes': '{{payload.note}}'
		});
		await fireEvent.input(answersTextarea(), {
			target: { value: '{"urn:my-form:question:notes":' }
		});
		expect(actionConfig().fields.answers).toEqual({
			'urn:my-form:question:notes': '{{payload.note}}'
		});
		expect(document.body.textContent).toContain('Invalid JSON');
	});

	it('keeps a valid edit as typed and clears the table when emptied', async () => {
		const { actionConfig } = renderAnswers({
			'urn:my-form:question:notes': '{{payload.note}}'
		});
		const textarea = answersTextarea();
		const compact = '{"urn:my-form:question:notes":"Updated"}';
		await fireEvent.input(textarea, { target: { value: compact } });
		expect(textarea.value).toBe(compact);
		expect(actionConfig().fields.answers).toEqual({
			'urn:my-form:question:notes': 'Updated'
		});
		await fireEvent.input(textarea, { target: { value: '' } });
		expect(actionConfig().fields).not.toHaveProperty('answers');
	});

	it('reloads the answers table after undo/redo restores the same node', async () => {
		const { selectedNode, rerender } = renderAnswers({
			'urn:my-form:question:notes': '{{payload.note}}'
		});
		await fireEvent.input(answersTextarea(), {
			target: { value: '{"broken":' }
		});
		expect(answersTextarea().value).toBe('{"broken":');

		// Undo swaps the config under the same node and bumps restoreCount.
		selectedNode.data.domain.action_config = {
			type: 'create_object',
			model: 'quick_form_response',
			folder: '',
			fields: {
				quick_form: 'urn:my-form:quick_form:review',
				answers: { 'urn:my-form:question:notes': 'Restored' }
			},
			upsert: false
		};
		await rerender({ restoreCount: 1 });
		flushSync();

		expect(answersTextarea().value).toContain('"urn:my-form:question:notes": "Restored"');
		expect(document.body.textContent).not.toContain('Invalid JSON');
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
