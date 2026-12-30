/** What a quick form is for and what it does, worked out by the server. */
export interface FormGuide {
	use_when: string;
	/** Message keys: the name of what is written, and the sentence saying it. */
	effects: { label: string; text: string }[];
	/** Forms doing the same thing, on a form's own pages only. */
	similar?: { id: string; name: string; use_when: string }[];
}
