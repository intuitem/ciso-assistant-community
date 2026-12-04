import { m } from '#paraglide/messages.js';

// Presentation (label + icon) of the built-in document types, shared by the catalog,
// the reader, and any other document-facing surface. Types are Terminology entries
// (field_path "document.type"), so custom ones also exist: they show their name.
export const DOCUMENT_TYPES: { key: string; label: () => string; icon: string }[] = [
	{ key: 'policy', label: m.policy, icon: 'fa-shield-halved' },
	{ key: 'procedure', label: m.procedure, icon: 'fa-list-check' },
	{ key: 'charter', label: m.charter, icon: 'fa-scroll' },
	{ key: 'record', label: m.record, icon: 'fa-box-archive' },
	{ key: 'meeting_minutes', label: m.meetingMinutes, icon: 'fa-users' },
	{ key: 'other', label: m.other, icon: 'fa-file-lines' }
];

const META: Record<string, { label: () => string; icon: string }> = Object.fromEntries(
	DOCUMENT_TYPES.map((t) => [t.key, t])
);

export const documentTypeLabel = (t: string): string => META[t]?.label() ?? t;
export const documentTypeIcon = (t: string): string => META[t]?.icon ?? 'fa-file-lines';

export const documentTypesWith = (keys: Iterable<string | null | undefined>) => [
	...DOCUMENT_TYPES,
	...[...new Set(keys)]
		.filter((k): k is string => !!k && !META[k])
		.sort()
		.map((key) => ({ key, label: () => key, icon: documentTypeIcon(key) }))
];
