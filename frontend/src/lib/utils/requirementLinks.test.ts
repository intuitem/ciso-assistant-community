import { beforeEach, describe, expect, it, vi } from 'vitest';
import { actions as auditeeActions } from '../../routes/(app)/(third-party)/auditee-assessments/[id=uuid]/+page.server';
import { actions as tableModeActions } from '../../routes/(app)/(third-party)/compliance-assessments/[id=uuid]/table-mode/+page.server';
import { updateLinksAction } from './requirementLinks';

vi.mock('sveltekit-flash-message/server', () => ({ setFlash: vi.fn() }));

const ID = '0a1b2c3d-0000-4000-8000-000000000001';
const LINKED = '0a1b2c3d-0000-4000-8000-000000000002';

// What the dialog submits: the record as it was when the page was loaded.
const STALE_FORM = {
	status: 'to_do',
	result: 'not_assessed',
	score: 1,
	observation: 'Old text',
	folder: '0a1b2c3d-0000-4000-8000-000000000003',
	compliance_assessment: '0a1b2c3d-0000-4000-8000-000000000004',
	evidences: [LINKED],
	applied_controls: [LINKED],
	task_templates: [LINKED]
};

describe.each([
	['table mode', tableModeActions],
	['respondent view', auditeeActions]
])('update action of the %s', (_, actions) => {
	const save = vi.fn(async (..._: unknown[]) => Response.json({ id: ID }));

	async function submit(query: string): Promise<Record<string, unknown>> {
		const url = new URL(`http://localhost/page${query}`);
		const body = new FormData();
		for (const [name, value] of Object.entries(STALE_FORM)) body.set(name, String(value));
		const event = { url, request: new Request(url, { method: 'POST', body }), fetch: save };
		await actions.update(event as any);
		expect(save).toHaveBeenCalledOnce();
		return JSON.parse((save.mock.calls[0][1] as RequestInit).body as string);
	}

	beforeEach(() => save.mockClear());

	it.each([
		['selectEvidences', 'evidences'],
		['selectAppliedControls', 'applied_controls'],
		['selectTaskTemplates', 'task_templates']
	])('saves only the list edited in the %s dialog', async (context, field) => {
		expect(await submit(updateLinksAction(ID, context))).toEqual({ [field]: [LINKED] });
	});

	it('still saves the whole form when no list is named', async () => {
		expect(await submit(`?/update&id=${ID}`)).toMatchObject({ score: 1, observation: 'Old text' });
	});
});
