import { describe, expect, it } from 'vitest';
import {
	answerText,
	buildSteps,
	completesQuestion,
	firstStep,
	isAnswered,
	nextRemaining
} from './form-steps';

const pages = [
	{
		urn: 'p1',
		questions: {
			q1: { type: 'boolean' },
			q2: { type: 'text', depends_on: { question: 'q1', answers: [false], condition: 'any' } }
		}
	},
	{ urn: 'p2', questions: {} }
];
const urns = (answers: Record<string, any>) => buildSteps(pages, answers).map((s) => s.urn);

describe('buildSteps', () => {
	it('follows conditions and keeps pages without questions', () => {
		expect(urns({})).toEqual(['q1', 'p2']);
		expect(urns({ q1: false })).toEqual(['q1', 'q2', 'p2']);
	});

	it('hides a question whose parent is hidden on another page', () => {
		const on = (question: string) => ({ question, answers: [true], condition: 'any' });
		const form = [
			{ urn: 'a', questions: { a1: { type: 'boolean' } } },
			{ urn: 'b', hidden: true, questions: { b1: { type: 'boolean', depends_on: on('a1') } } },
			{ urn: 'c', questions: { c1: { type: 'text', depends_on: on('b1') } } }
		];
		const shown = (a1: boolean) => buildSteps(form, { a1, b1: true }).map((s) => s.urn);
		expect(shown(true)).toEqual(['a1', 'c1']);
		expect(shown(false)).toEqual(['a1', 'c']);
	});
});

describe('isAnswered', () => {
	const answered = (type: string, value: unknown) =>
		isAnswered({ urn: 'q', page: {}, question: { type } }, { answers: { q: value } });

	it('counts no and zero as answers, not blanks', () => {
		expect(answered('boolean', false)).toBe(true);
		expect(answered('number', 0)).toBe(true);
		expect(answered('text', '')).toBe(false);
		expect(answered('multiple_choice', [])).toBe(false);
	});

	it('looks at uploads for a file question', () => {
		const step = { urn: 'q', page: {}, question: { type: 'file' } };
		expect(isAnswered(step, { answers: {}, attachments: { q: [{}] } })).toBe(true);
		expect(isAnswered(step, { answers: {} })).toBe(false);
	});
});

describe('firstStep', () => {
	const form = [{ urn: 'intro', questions: {} }, ...pages];
	const first = (answers: Record<string, any>, from: any[] = form) =>
		firstStep(buildSteps(from, answers), { answers })?.urn;

	it('opens a new form at its start and a started one at the first gap', () => {
		expect(first({})).toBe('intro');
		expect(first({}, [form[0]])).toBe('intro');
		expect(first({ q1: false })).toBe('q2');
		expect(first({ q1: true })).toBeUndefined();
	});
});

describe('nextRemaining', () => {
	const form = [
		{ urn: 'a', questions: { a1: {}, a2: {} } },
		{ urn: 'b', questions: { b1: {} } },
		{ urn: 'c' },
		{ urn: 'd', questions: { d1: {} } }
	];
	const after = (urn: string, ...shown: string[]) =>
		nextRemaining(
			form,
			urn,
			shown.map((s) => ({ urn: s, page: {} }))
		)?.urn;

	it('goes to what follows a page that just disappeared', () => {
		expect(after('b1', 'a1', 'a2', 'd1')).toBe('d1');
		expect(after('d1', 'a1', 'a2')).toBeUndefined();
	});

	it('does not skip a page revealed by the same answer', () => {
		expect(after('b1', 'a1', 'c', 'd1')).toBe('c');
	});
});

describe('completesQuestion', () => {
	it.each([
		[{ type: 'unique_choice' }, 'a', true],
		[{ type: 'unique_choice' }, null, false],
		[{ type: 'unique_choice', config: { widget: 'slider' } }, 'a', false],
		[{ type: 'multiple_choice' }, ['a'], false],
		[{ type: 'boolean' }, false, true],
		[{ type: 'number' }, 3, false],
		[{ type: 'date' }, '2027-01-01', false],
		[{ type: 'text' }, 'a', false],
		[{ type: 'object_reference' }, ['a'], true],
		[{ type: 'object_reference' }, [], false],
		[{ type: 'object_reference', config: { multiple: true } }, ['a'], false]
	])('%o with %o: %s', (question, value, expected) => {
		expect(completesQuestion(question, value)).toBe(expected);
	});
});

describe('answerText', () => {
	it('names choices, objects and files', () => {
		const text = (question: any, data: any) =>
			answerText({ urn: 'q', page: {}, question }, { answers: {}, ...data }, 'Yes', 'No');
		const choices = [
			{ urn: 'a', value: 'A' },
			{ urn: 'b', value: 'B' }
		];
		expect(text({ type: 'multiple_choice', choices }, { answers: { q: ['a', 'b'] } })).toBe('A, B');
		expect(text({ type: 'boolean' }, { answers: { q: false } })).toBe('No');
		expect(text({ type: 'number' }, { answers: { q: 0 } })).toBe('0');
		expect(
			text(
				{ type: 'object_reference' },
				{ answers: { q: ['x'] }, references: { q: [{ id: 'x', label: 'X' }] } }
			)
		).toBe('X');
		expect(text({ type: 'file' }, { attachments: { q: [{ filename: 'f.pdf' }] } })).toBe('f.pdf');
	});
});
