import { m } from '#paraglide/messages.js';

/** What the backend answers when a custom PowerPoint template fails (`deck_failure`). */
export interface PptxTemplateFailure {
	error?: string;
	problem?: string;
	slide?: number | null;
	reasons?: string[];
}

const PROBLEMS: Record<string, () => string> = {
	syntax: m.pptxProblemSyntax,
	unknownVariable: m.pptxProblemUnknownVariable,
	optionalData: m.pptxProblemOptionalData,
	notAllowed: m.pptxProblemNotAllowed,
	misplacedTag: m.pptxProblemMisplacedTag,
	wrongValue: m.pptxProblemWrongValue
};

const REASONS: Record<string, () => string> = {
	macros: m.pptxReasonMacros,
	embeddedObject: m.pptxReasonEmbeddedObject,
	activeX: m.pptxReasonActiveX,
	webExtension: m.pptxReasonWebExtension,
	externalContent: m.pptxReasonExternalContent,
	unsupportedLink: m.pptxReasonUnsupportedLink,
	tooLarge: m.pptxReasonTooLarge,
	invalidFile: m.pptxReasonInvalidFile
};

/** The failure in words, or undefined when it is not about a PowerPoint template. */
export function pptxTemplateError(failure: PptxTemplateFailure | null): string | undefined {
	switch (failure?.error) {
		case 'pptxTemplateInvalid': {
			const problem = PROBLEMS[failure.problem ?? '']?.();
			return problem && failure.slide
				? m.pptxTemplateInvalid({ slide: failure.slide, problem })
				: m.pptxTemplateFailed();
		}
		case 'pptxTemplateRejected':
			return m.pptxTemplateRejected({
				reasons: (failure.reasons ?? []).map((reason) => REASONS[reason]?.() ?? reason).join(', ')
			});
		case 'pptxTemplateTooHeavy':
			return m.pptxTemplateTooHeavy();
		case 'pptxTemplateFailed':
			return m.pptxTemplateFailed();
	}
}

/** The message of a failed deck export. */
export async function deckExportError(res: Response): Promise<string> {
	return (
		pptxTemplateError(await res.json().catch(() => null)) ?? 'Error fetching the PowerPoint file'
	);
}
