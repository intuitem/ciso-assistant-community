import { m } from '#paraglide/messages.js';

type Tile = { kind: string; title?: string; description?: string; target?: Record<string, any> };

/** What an item needs before it can be published. Drafts can be saved without it.
 *  `required` on the selects is decorative: the design saves as JSON, never as a native
 *  form submit. */
export function tileMissingField(item: Tile): string | null {
	const t = item.target ?? {};
	// Paragraphs need no heading of their own: the section often has one.
	if (item.kind === 'text') return item.description?.trim() ? null : m.text();
	// A framework item falls back on the framework's name.
	if (!item.title?.trim() && item.kind !== 'framework')
		return item.kind === 'question' ? m.question() : m.title();
	switch (item.kind) {
		case 'create':
		case 'navigate':
			return t.model ? null : m.model();
		case 'assessment':
			return t.framework ? null : m.framework();
		case 'quickForm':
			// Either wiring will do: a publication carries its own form.
			return t.publication || t.quick_form ? null : m.quickForm();
		case 'framework':
			return t.snapshot ? null : m.frameworkSnapshot();
		case 'certificationDocument':
			if (t.dest === 'document') return t.token ? null : m.file();
			return t.url ? null : m.url();
		case 'external':
		case 'link':
			return t.url ? null : m.url();
		case 'question':
			return item.description?.trim() ? null : m.answer();
		case 'update':
			return t.date ? null : m.date();
		default:
			return null;
	}
}

export const tileIssue = (item: Tile): string | null => {
	const field = tileMissingField(item);
	return field ? m.portalItemMissing({ field }) : null;
};

export const countIncompleteTiles = (sections: { items?: Tile[] }[]): number =>
	sections.reduce(
		(n, s) => n + (s.items ?? []).filter((i) => tileMissingField(i) !== null).length,
		0
	);

/** Identifies what the author typed, to tell whether something is left to save. Opening an
 *  item fills its selects and checkboxes with their defaults, which is not an edit. */
export const contentKey = (value: unknown): string =>
	JSON.stringify(value, (key, v) =>
		v === '' ||
		v === null ||
		v === false ||
		key === 'id' ||
		(key === 'dest' && v === 'link') ||
		(key === 'mode' && v === 'full') ||
		(Array.isArray(v) && !v.length)
			? undefined
			: v
	);
