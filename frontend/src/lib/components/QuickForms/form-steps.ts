import { isQuestionVisible } from '#lib/utils/helpers.js';

export type Step = { urn: string; page: any; question?: any };

export type Answered = {
	answers: Record<string, any>;
	attachments?: Record<string, any[]>;
	references?: Record<string, any[]>;
};

/** The questions of every page, hidden ones included: a condition may point at any of them. */
export function allQuestions(pages: any[]): Record<string, any> {
	return Object.assign({}, ...pages.map((page) => page.questions));
}

/** Every question to show, in order. A page without any keeps a step for its text. */
export function buildSteps(pages: any[], answers: Record<string, any>): Step[] {
	const questions = allQuestions(pages);
	return pages.flatMap((page) => {
		if (page.hidden) return [];
		const visible = Object.entries<any>(page.questions ?? {}).filter(([, question]) =>
			isQuestionVisible(question, answers, questions)
		);
		return visible.length
			? visible.map(([urn, question]) => ({ urn, page, question }))
			: [{ urn: page.urn, page }];
	});
}

const hasValue = (value: unknown) =>
	Array.isArray(value) ? value.length > 0 : value !== null && value !== undefined && value !== '';

export function isAnswered({ urn, question }: Step, { answers, attachments }: Answered): boolean {
	if (!question) return true;
	return hasValue(question.type === 'file' ? attachments?.[urn] : answers[urn]);
}

/** Where to open the form: its start when nothing is answered, else the first gap. */
export function firstStep(steps: Step[], data: Answered): Step | undefined {
	const started = steps.some((s) => s.question && isAnswered(s, data));
	return started ? steps.find((s) => !isAnswered(s, data)) : steps[0];
}

/** The first step after `urn` in the form, wherever `urn` itself is now hidden. */
export function nextRemaining(pages: any[], urn: string, steps: Step[]): Step | undefined {
	const order = pages.flatMap((page) => [page.urn, ...Object.keys(page.questions ?? {})]);
	return steps.find((s) => order.indexOf(s.urn) > order.indexOf(urn));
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
