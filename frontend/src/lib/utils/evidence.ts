/** What an evidence picker shows beside each name. The type tells a document's
 *  evidence from a collected copy that has the same name; the status tells the
 *  evidence of a draft from that of a published document. */
export const EVIDENCE_OPTIONS_INFO_FIELDS = {
	fields: [
		{ field: 'type', translate: true },
		{ field: 'status', translate: true }
	],
	separator: ' · ',
	classes: 'text-surface-600-400'
};
