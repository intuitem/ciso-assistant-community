import { cleanup, render, screen } from '@testing-library/svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { page } from '$app/state';

// svelte-multiselect reads prefers-reduced-motion at import; jsdom has no matchMedia.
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
	globalThis.ResizeObserver ??= class {
		observe() {}
		unobserve() {}
		disconnect() {}
	} as unknown as typeof ResizeObserver;
});

vi.mock('#lib/components/Toast/stores.js', async (importOriginal) => {
	const actual = await importOriginal<Record<string, unknown>>();
	return {
		...actual,
		getToastStore: () => ({ open: () => {}, trigger: () => {}, close: () => {} })
	};
});
vi.mock('#lib/utils/access-control.js', async (importOriginal) => {
	const actual = await importOriginal<Record<string, unknown>>();
	return { ...actual, canPerformActionOnObject: () => false };
});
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

import Page from './+page.svelte';

function pageData(
	status: string,
	observation: string | null = 'First line\nSecond line',
	resolution = status === 'closed' ? 'rejected' : ''
) {
	return {
		response: {
			id: 'resp-1',
			ref_id: 'REF-000001',
			name: 'Access request',
			status,
			resolution,
			observation,
			quick_form: { id: 'form-1', name: 'Access form', str: 'Access form' },
			folder: { id: 'folder-1', str: 'Acme' },
			decision_labels: {},
			respondents: [],
			reviewers: [],
			assignee: null,
			submitted_by: null,
			decided_by: null,
			subject_locked: false,
			is_deletable: false
		},
		content: {
			quick_form: {
				id: 'form-1',
				name: 'Access form',
				description: null,
				guide: null,
				decision_labels: {},
				answering_mode: 'classic'
			},
			pages: [],
			answers: {},
			attachments: {},
			references: {},
			progress: { answered_count: 0, total_count: 0, complete: false },
			hidden_pages: [],
			computed_outcome: {},
			computed_values: {},
			ratings: [],
			missing_required: [],
			can_edit_answers: false,
			can_review: false,
			on_submit: null,
			applications: [],
			produced_objects: [],
			projection: [],
			facts: {}
		},
		acceptPreview: [],
		suggestedActions: [],
		URLModel: 'quick-form-responses',
		viewerIsRequester: true,
		title: 'Access request'
	};
}

function open(status: string, observation?: string | null, resolution?: string) {
	page.url = new URL('http://localhost/quick-form-responses/resp-1');
	page.params = { id: 'resp-1' };
	page.data = { user: { id: 'user-1' } };
	return render(Page, { props: { data: pageData(status, observation, resolution) } } as never);
}

function noteBox() {
	const span = screen.getByText(/First line/);
	return { span, box: span.parentElement as HTMLElement };
}

afterEach(() => {
	cleanup();
	document.body.innerHTML = '';
});

describe('reviewer note on a quick form response', () => {
	it('shows the note with warning colours on a draft sent back', () => {
		open('draft');
		const { span, box } = noteBox();
		expect(span).toHaveClass('whitespace-pre-line');
		expect(span).toHaveClass('wrap-anywhere');
		expect(span.textContent).toBe('First line\nSecond line');
		expect(box.className).toContain('border-warning-300');
		expect(box.className).toContain('bg-warning-50');
		expect(box.className).not.toContain('bg-surface-100-900');
	});

	it('shows the note with neutral colours once the response is closed', () => {
		open('closed');
		const { span, box } = noteBox();
		expect(span).toHaveClass('whitespace-pre-line');
		expect(span).toHaveClass('wrap-anywhere');
		expect(span.textContent).toBe('First line\nSecond line');
		expect(box).toHaveTextContent('quickFormReviewerObservation');
		expect(box.className).toContain('border-surface-200-800');
		expect(box.className).toContain('bg-surface-100-900');
		expect(box.className).not.toContain('warning');
	});

	it('names the result of a closed response', () => {
		open('closed');
		expect(screen.getByTestId('response-resolution')).toHaveTextContent('quickFormRejected');
		cleanup();
		const data = pageData('closed');
		data.response.decision_labels = { reject: 'Refuse', rejected: 'Refused' };
		render(Page, { props: { data } } as never);
		expect(screen.getByTestId('response-resolution')).toHaveTextContent('Refused');
		cleanup();
		open('in_review');
		expect(screen.queryByTestId('response-resolution')).toBeNull();
	});

	it('hides the note of a request its author dropped', () => {
		open('closed', undefined, 'dropped');
		expect(screen.queryByText(/First line/)).toBeNull();
	});

	it('keeps the note hidden while the response is submitted', () => {
		open('submitted');
		expect(screen.queryByText(/First line/)).toBeNull();
	});

	it('keeps the note hidden while the response is in review', () => {
		open('in_review');
		expect(screen.queryByText(/First line/)).toBeNull();
	});
});
