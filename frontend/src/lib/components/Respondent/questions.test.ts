import { describe, expect, it } from 'vitest';
import { answerText, missingQuestions } from './questions.js';

const questions = {
	q1: {
		type: 'unique_choice',
		choices: [
			{ urn: 'c1', value: 'Yes, always' },
			{ urn: 'c2', value: 'Never' }
		]
	},
	q2: { type: 'text', depends_on: { question: 'q1', answers: ['c1'] } },
	q3: { type: 'text', required: false },
	q4: { type: 'boolean' },
	q5: { type: 'file' }
};
const missing = (answers: Record<string, unknown>) =>
	missingQuestions(questions, answers).map(({ urn }) => urn);

describe('missingQuestions', () => {
	it('ignores optional, hidden and unanswerable questions', () => {
		expect(missing({})).toEqual(['q1', 'q4']);
	});
	it('asks for a follow-up question once it shows', () => {
		expect(missing({ q1: 'c1', q4: false })).toEqual(['q2']);
		expect(missing({ q1: 'c2', q4: false })).toEqual([]);
	});
	it('treats an empty text as unanswered', () => {
		expect(missing({ q1: 'c1', q2: '', q4: true })).toEqual(['q2']);
	});
});

describe('answerText', () => {
	it('shows choice labels and raw values', () => {
		expect(answerText(questions.q1, 'c1')).toBe('Yes, always');
		expect(answerText(questions.q1, ['c1', 'c2'])).toBe('Yes, always, Never');
		expect(answerText({ type: 'number' }, 0)).toBe('0');
		expect(answerText(questions.q1, null)).toBe('');
	});
});
