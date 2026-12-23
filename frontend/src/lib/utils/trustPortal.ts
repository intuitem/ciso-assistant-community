// Helpers for the public trust center pages. They render anonymously, so author-supplied
// values are checked again here even though the backend validates them.
import { isSafeExternalUrl } from '#lib/utils/external-links.js';

// The app's violet and pink (violet-600, pink-600): white text stays readable across the gradient.
export const DEFAULT_ACCENT_HEX = '#7f22fe';
const DEFAULT_ACCENT = `--portal-accent: ${DEFAULT_ACCENT_HEX}; --portal-on-accent: #fff; --portal-banner: linear-gradient(to right, ${DEFAULT_ACCENT_HEX}, #e60076)`;

const parseColor = (value: unknown): number[] | null => {
	const color = String(value ?? '').trim();
	const hex = /^#([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$/i.exec(color)?.[1];
	if (hex) {
		const full = hex.length < 5 ? [...hex].map((c) => c + c).join('') : hex;
		return [0, 2, 4].map((i) => parseInt(full.slice(i, i + 2), 16));
	}
	if (/^rgba?\([\d.,\s/%]+\)$/i.test(color)) {
		const channels = (color.match(/[\d.]+%?/g) ?? [])
			.slice(0, 3)
			.map((c) => Math.min(255, Math.round(parseFloat(c) * (c.endsWith('%') ? 2.55 : 1))));
		if (channels.length === 3 && !channels.some(isNaN)) return channels;
	}
	return null;
};

/** CSS variables for the accent and the text on top of it (white or black, whichever reads best).
 *  Only the default has a gradient banner; a chosen accent is used as is. */
export const accentStyle = (value: unknown): string => {
	const rgb = parseColor(value);
	if (!rgb) return DEFAULT_ACCENT;
	const [r, g, b] = rgb
		.map((c) => c / 255)
		.map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
	const luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b;
	const on = 1.05 / (luminance + 0.05) >= 4.5 ? '#fff' : '#000';
	return `--portal-accent: rgb(${rgb.join(', ')}); --portal-on-accent: ${on}`;
};

/** The portal's own logo, or else the one of the instance, on the editions that have one. */
export const logoSrc = (
	branding: Record<string, any> | null | undefined,
	instance?: { logo?: string | null; logo_hash?: string | null }
): string | null => {
	if (isSafeExternalUrl(branding?.logo_url)) return branding!.logo_url;
	return instance?.logo ? `/logo?v=${encodeURIComponent(instance.logo_hash ?? '')}` : null;
};

/** Where a public tile leads, or null when it leads nowhere. */
export const tileHref = (item: any, portalToken?: string): string | null => {
	const target = item.target ?? {};
	if (item.kind === 'framework') {
		if (!item.snapshot?.token) return null;
		const query = portalToken ? `?portal=${encodeURIComponent(portalToken)}` : '';
		return `/trust/snapshot/${encodeURIComponent(item.snapshot.token)}${query}`;
	}
	if (item.kind === 'certificationDocument' && target.dest === 'document')
		return target.token ? `/trust/documents/${encodeURIComponent(target.token)}` : null;
	if (['certificationDocument', 'external', 'subprocessor'].includes(item.kind))
		return isSafeExternalUrl(target.url) ? target.url : null;
	return null;
};

// Certifications and plain files share one tile kind: a validity period or a badge tells them apart.
const isCertification = (item: any): boolean =>
	item.kind === 'certificationDocument' &&
	!!(item.target?.valid_from || item.target?.valid_until || item.target?.image_url);

const isFileOrLink = (item: any): boolean =>
	item.kind === 'external' || (item.kind === 'certificationDocument' && !isCertification(item));

// Entries typed by the author, shown as paragraphs, a table, a questionnaire, a news list
// and themed cards.
export const TEXT_BLOCKS = ['text', 'subprocessor', 'question', 'update', 'control'] as const;
type TextBlock = (typeof TEXT_BLOCKS)[number];

/** The author's choice, otherwise whatever suits a section made of one sort of entry. */
export const sectionLayout = (section: any): 'grid' | 'list' | TextBlock => {
	if (section.layout === 'grid' || section.layout === 'list') return section.layout;
	const items = section.items ?? [];
	if (!items.length) return 'grid';
	if (items.every(isFileOrLink)) return 'list';
	return TEXT_BLOCKS.find((kind) => items.every((i: any) => i.kind === kind)) ?? 'grid';
};

export const latestFirst = (items: any[]): any[] =>
	[...items].sort((a, b) => String(b.target?.date ?? '').localeCompare(a.target?.date ?? ''));

/** One card per theme, in the order the themes first appear. Controls without one come last. */
export const controlsByTheme = (items: any[]): { theme: string; items: any[] }[] => {
	const themes = new Map<string, any[]>();
	for (const item of items) {
		const theme = (item.target?.theme ?? '').trim();
		themes.set(theme, [...(themes.get(theme) ?? []), item]);
	}
	return [...themes]
		.map(([theme, items]) => ({ theme, items }))
		.sort((a, b) => Number(!a.theme) - Number(!b.theme));
};

/** Entries for the active controls the author picked. Only their name is copied. The same
 *  control can exist in several domains: names in `known` or already seen are skipped. */
export const controlsFrom = (
	picked: any[],
	known: string[],
	translate: (label: string) => string
): any[] => {
	const seen = new Set(known.map((n) => n.trim().toLowerCase()));
	const entries: any[] = [];
	for (const { id, name, status, csf_function, category } of picked) {
		const key = name.trim().toLowerCase();
		if (status !== 'active' || seen.has(key)) continue;
		seen.add(key);
		const theme = csf_function || category;
		entries.push({
			icon: 'fa-shield-halved',
			title: name,
			description: '',
			kind: 'control',
			target: { theme: theme ? translate(theme) : '', control: id }
		});
	}
	return entries;
};

/** Names of the controls in `after` that `before` does not show, once each. */
export const newControlNames = (before: any[], after: any[]): string[] => {
	const names = (sections: any[]): string[] =>
		sections.flatMap((s) =>
			(s.items ?? []).filter((i: any) => i.kind === 'control').map((i: any) => i.title.trim())
		);
	const known = new Set(names(before));
	return [...new Set(names(after))].filter((name) => !known.has(name));
};

/** Long sections start folded, but never to hide just one or two entries. */
export const foldedItems = (items: any[]): any[] => (items.length > 10 ? items.slice(0, 8) : items);

/** One entry per company from the sub-processors of the privacy register. A company can
 *  work on several processings: its countries are put together. Names in `known` are skipped. */
export const subprocessorsFrom = (contractors: any[], known: string[], locale: string): any[] => {
	const seen = new Set(known.map((n) => n.trim().toLowerCase()));
	const regions = new Intl.DisplayNames([locale], { type: 'region' });
	const country = (code: string) => {
		try {
			return regions.of(code) ?? code;
		} catch {
			return code;
		}
	};
	const found = new Map<string, { name: string; purpose: string; countries: Set<string> }>();
	for (const c of contractors) {
		const name = (c.entity?.str || c.name || '').trim();
		const key = name.toLowerCase();
		if (!name || seen.has(key)) continue;
		const entry = found.get(key) ?? { name, purpose: '', countries: new Set<string>() };
		entry.purpose ||= (c.description ?? '').trim().slice(0, 500);
		if (c.country) entry.countries.add(country(c.country));
		found.set(key, entry);
	}
	return [...found.values()].map(({ name, purpose, countries }) => ({
		icon: 'fa-building',
		title: name,
		description: '',
		kind: 'subprocessor',
		target: { purpose, location: [...countries].join(', ').slice(0, 200) }
	}));
};

/** The files a visitor has to ask for. The same file can sit on several tiles. */
export const filesOnRequest = (sections: any[]): any[] => {
	const files = new Map<string, any>();
	for (const item of sections.flatMap((s) => s.items ?? []))
		if (item.document?.request_id && !files.has(item.document.request_id))
			files.set(item.document.request_id, item);
	return [...files.values()];
};

/** The first section sits right under the banner when it only holds certifications. */
export const startsWithCertifications = (sections: any[]): boolean => {
	const first = sections[0];
	return (
		!!first?.items?.length && first.items.every(isCertification) && sectionLayout(first) === 'grid'
	);
};

export const fileLabel = (document: { size?: number; extension?: string } | undefined): string => {
	const size = document?.size;
	return [
		document?.extension?.toUpperCase(),
		size &&
			(size < 1024 * 1024
				? `${Math.max(1, Math.round(size / 1024))} KB`
				: `${(size / 1024 / 1024).toFixed(1)} MB`)
	]
		.filter(Boolean)
		.join(', ');
};
