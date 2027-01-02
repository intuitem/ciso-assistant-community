import { render, screen } from '@testing-library/svelte';
import { describe, expect, it } from 'vitest';
import Question from './Question.svelte';

const on = (question: string) => ({ question, answers: [true], condition: 'any' });
const child = { c: { type: 'text', text: 'Child', depends_on: on('b') } };
const form = {
	a: { type: 'boolean', text: 'Grandparent' },
	b: { type: 'boolean', text: 'Parent', depends_on: on('a') },
	...child
};
const show = (a: boolean) =>
	render(Question, {
		questions: child,
		allQuestions: form,
		initialValue: { a, b: true },
		field: 'answers'
	});

describe('Question', () => {
	it('shows a question while its parent on another page is shown', () => {
		show(true);
		expect(screen.queryByText('Child')).not.toBeNull();
	});

	it('hides a question whose parent on another page is hidden', () => {
		show(false);
		expect(screen.queryByText('Child')).toBeNull();
	});
});
