import { isQuestionVisible } from '#lib/utils/helpers.js';
import { m } from '#paraglide/messages.js';

type Questions = Record<string, any> | null | undefined;
type Answers = Record<string, any> | null | undefined;

// The questionnaire page offers no way to answer these types.
const NOT_ANSWERABLE = ['file', 'object_reference'];

export function hasAnswer(value: unknown): boolean {
	return Array.isArray(value) ? value.length > 0 : value != null && value !== '';
}

export function visibleQuestions(questions: Questions, answers: Answers) {
	return Object.entries(questions ?? {})
		.filter(([, question]) => isQuestionVisible(question, answers ?? {}, questions))
		.map(([urn, question]) => ({ urn, question }));
}

export function missingQuestions(questions: Questions, answers: Answers) {
	return visibleQuestions(questions, answers).filter(
		({ urn, question }) =>
			question.required !== false &&
			!NOT_ANSWERABLE.includes(question.type) &&
			!hasAnswer(answers?.[urn])
	);
}

export function answerText(question: Record<string, any>, value: any): string {
	if (!hasAnswer(value)) return '';
	if (typeof value === 'boolean') return value ? m.yes() : m.no();
	return [value]
		.flat()
		.map((v) => question.choices?.find((c: Record<string, any>) => c.urn === v)?.value ?? v)
		.join(', ');
}
