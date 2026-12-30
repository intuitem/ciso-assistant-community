import { isQuestionVisible } from '#lib/utils/helpers.js';

export type Step = { urn: string; page: any; question?: any };

export type Answered = {
	answers: Record<string, any>;
	attachments?: Record<string, any[]>;
	references?: Record<string, any[]>;
};

/** Every question to show, in order. A page without any keeps a step for its text. */
export function buildSteps(pages: any[], answers: Record<string, any>): Step[] {
	return pages.flatMap((page) => {
		const questions = page.questions ?? {};
		const visible = Object.entries<any>(questions).filter(([, question]) =>
			isQuestionVisible(question, answers, questions)
		);
		return visible.length
			? visible.map(([urn, question]) => ({ urn, page, question }))
			: [{ urn: page.urn, page }];
	});
}

const hasValue = (value: unknown) =>
	Array.isArray(value)
		? value.length > 0
		: value !== null && value !== undefined && String(value).trim() !== '';

export function isAnswered({ urn, question }: Step, { answers, attachments }: Answered): boolean {
	if (!question) return true;
	return hasValue(question.type === 'file' ? attachments?.[urn] : answers[urn]);
}

/** Whether this answer finishes the question, so the form can move on by itself. */
export function completesQuestion(question: any, value: unknown): boolean {
	if (!hasValue(value)) return false;
	if (question.type === 'unique_choice') return question.config?.widget !== 'slider';
	if (question.type === 'object_reference') return !question.config?.multiple;
	return question.type === 'boolean';
}

export function answerText(
	{ urn, question }: Step,
	{ answers, attachments, references }: Answered,
	yes: string,
	no: string
): string {
	const value = answers[urn];
	if (question.type === 'boolean') return value ? yes : no;
	if (question.type === 'file') return attachments?.[urn]?.map((f) => f.filename).join(', ') ?? '';
	const named: [string, string][] =
		question.type === 'object_reference'
			? (references?.[urn] ?? []).map((o) => [o.id, o.label])
			: (question.choices ?? []).map((c: any) => [c.urn, c.value]);
	const names = new Map(named);
	return [value]
		.flat()
		.map((v) => names.get(v) ?? String(v))
		.join(', ');
}
