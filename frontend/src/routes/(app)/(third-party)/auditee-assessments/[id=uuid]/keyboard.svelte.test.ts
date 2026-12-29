import { fireEvent, render, screen } from '@testing-library/svelte';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import AssignmentPage from './+page.svelte';

vi.hoisted(() => {
	window.matchMedia ??= (() => ({
		matches: false,
		addEventListener: () => {},
		removeEventListener: () => {}
	})) as unknown as typeof window.matchMedia;
	window.ResizeObserver ??= class {
		observe() {}
		unobserve() {}
		disconnect() {}
	} as unknown as typeof ResizeObserver;
	window.scrollTo = () => {};
});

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
vi.mock('#lib/components/Modals/stores.js', () => ({
	getModalStore: () => ({ trigger: vi.fn() })
}));

const requirement = (n: number) => ({ id: `req-${n}`, order_id: n, name: `Requirement ${n}` });
const requirementAssessment = (n: number) => ({
	id: `ra-${n}`,
	requirement: requirement(n),
	assessable: true,
	result: 'non_compliant',
	observation: '',
	answers: {},
	scoreForm: {}
});

describe('keyboard on the assignment page', () => {
	beforeEach(() => {
		vi.stubGlobal(
			'fetch',
			vi.fn(() => new Promise(() => {}))
		);
		render(AssignmentPage, {
			props: {
				form: null,
				data: {
					viewerRole: 'auditor',
					assignment: { id: 'assignment', status: 'in_progress', events: [], actor: [] },
					compliance_assessment: { id: 'ca', name: 'Audit', status: 'in_progress' },
					requirements: [requirement(1), requirement(2)],
					requirement_assessments: [requirementAssessment(1), requirementAssessment(2)]
				}
			} as any
		});
	});

	const press = (key: string) =>
		fireEvent.keyDown(document.activeElement ?? document.body, { key });
	const shown = () => screen.getByRole('heading', { name: /Requirement/ }).textContent?.trim();
	const result = () => screen.getByTestId('result-field').querySelector('input')!;

	it('moves on with n and p while a result has the focus', async () => {
		result().focus();
		await press('n');
		expect(shown()).toBe('Requirement 2');
		result().focus();
		await press('p');
		expect(shown()).toBe('Requirement 1');
	});

	it('leaves the arrow keys to a focused result', async () => {
		result().focus();
		// False would mean that the page took the key.
		expect(await press('ArrowRight')).toBe(true);
		expect(shown()).toBe('Requirement 1');
	});
});
