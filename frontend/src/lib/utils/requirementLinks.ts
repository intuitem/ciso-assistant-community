// The "select existing objects" dialogs of an audit page edit one list of links, but their
// form holds the whole requirement assessment as it was when the page was loaded. Only that
// list may be saved, or the dialog puts back scores, observations and answers saved since.

/** The list each dialog context of RequirementAssessmentForm edits. */
const LINK_FIELDS: Record<string, string> = {
	selectAppliedControls: 'applied_controls',
	selectTaskTemplates: 'task_templates',
	selectEvidences: 'evidences'
};

/** The form action that saves the links edited in a dialog. */
export function updateLinksAction(id: string, context: string): string {
	return `?/update&id=${id}&field=${LINK_FIELDS[context]}`;
}

/** The part of the submitted form that `updateLinksAction` is about; all of it without a list. */
export function editedLinks(url: URL, values: Record<string, unknown>): Record<string, unknown> {
	const field = url.searchParams.get('field') ?? '';
	return Object.values(LINK_FIELDS).includes(field) ? { [field]: values[field] } : { ...values };
}
