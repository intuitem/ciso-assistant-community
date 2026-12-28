import { describe, expect, it } from 'vitest';
import { applicableCompliance } from './portalResults';
import {
	accentStyle,
	fileLabel,
	latestFirst,
	subprocessorsFrom,
	controlsByTheme,
	controlsFrom,
	filesOnRequest,
	foldedItems,
	logoSrc,
	newControlNames,
	sectionLayout,
	startsWithCertifications,
	tileHref
} from './trustPortal';

const file = { kind: 'certificationDocument', target: { dest: 'document', token: 't' } };
const link = { kind: 'external', target: { url: 'https://acme.example' } };
const cert = {
	kind: 'certificationDocument',
	target: { ...file.target, valid_until: '2027-01-01' }
};
const framework = { kind: 'framework', snapshot: { token: 's' } };

describe('applicableCompliance', () => {
	it('leaves out what is not applicable', () => {
		expect(
			applicableCompliance({ compliant: 88, partially_compliant: 4, not_applicable: 1 })
		).toEqual({ compliant: 88, total: 92, percent: 96 });
	});
	it('counts what is not assessed', () => {
		expect(applicableCompliance({ compliant: 1, not_assessed: 3 })?.percent).toBe(25);
	});
	it('has no percentage without applicable requirements', () => {
		expect(applicableCompliance({ not_applicable: 5 })).toBeNull();
		expect(applicableCompliance(undefined)).toBeNull();
	});
	it('only says 100% when everything is compliant', () => {
		expect(applicableCompliance({ compliant: 999, non_compliant: 1 })?.percent).toBe(99);
		expect(applicableCompliance({ compliant: 5, not_applicable: 1 })?.percent).toBe(100);
	});
});

describe('accentStyle', () => {
	it('picks readable text for the accent', () => {
		expect(accentStyle('#0f5c63')).toBe(
			'--portal-accent: rgb(15, 92, 99); --portal-on-accent: #fff'
		);
		expect(accentStyle('#fd0')).toBe('--portal-accent: rgb(255, 221, 0); --portal-on-accent: #000');
		expect(accentStyle('rgba(100%, 0%, 0%, 0.5)')).toContain('rgb(255, 0, 0)');
	});
	it('falls back on the brand gradient', () => {
		for (const bad of [undefined, '', '#12345', 'rgb(1)', 'rgb(., ., .)', 'red;background:url(x)'])
			expect(accentStyle(bad)).toContain('linear-gradient');
	});
});

describe('sections', () => {
	it('lists files and links, and keeps the rest as cards', () => {
		expect(sectionLayout({ items: [file, link] })).toBe('list');
		expect(sectionLayout({ items: [file, cert] })).toBe('grid');
		expect(sectionLayout({ items: [framework] })).toBe('grid');
		expect(sectionLayout({ items: [] })).toBe('grid');
	});
	it('follows the author', () => {
		expect(sectionLayout({ layout: 'grid', items: [file] })).toBe('grid');
		expect(sectionLayout({ layout: 'list', items: [cert] })).toBe('list');
	});
	it('puts certifications under the banner only when they come first', () => {
		expect(startsWithCertifications([{ items: [cert] }])).toBe(true);
		expect(startsWithCertifications([{ items: [file] }, { items: [cert] }])).toBe(false);
		expect(startsWithCertifications([{ layout: 'list', items: [cert] }])).toBe(false);
		expect(startsWithCertifications([])).toBe(false);
	});
});

describe('links', () => {
	it('leads to the right page', () => {
		expect(tileHref(framework)).toBe('/trust/snapshot/s');
		expect(tileHref(framework, 'p')).toBe('/trust/snapshot/s?portal=p');
		expect(tileHref(file)).toBe('/trust/documents/t');
		expect(tileHref(link)).toBe('https://acme.example');
		expect(tileHref({ ...link, kind: 'subprocessor' })).toBe('https://acme.example');
	});
	it('refuses unsafe targets', () => {
		expect(tileHref({ kind: 'external', target: { url: 'javascript:alert(1)' } })).toBeNull();
		expect(logoSrc({ logo_url: 'javascript:alert(1)' })).toBeNull();
	});
	it('falls back to the logo of the instance', () => {
		const instance = { logo: 'logo.png', logo_hash: 'h' };
		const logo_url = 'https://acme.example/l.png';
		expect(logoSrc({ logo_url }, instance)).toBe(logo_url);
		expect(logoSrc({}, instance)).toBe('/logo?v=h');
		expect(logoSrc({}, { logo: '' })).toBeNull();
		expect(logoSrc({})).toBeNull();
	});
});

it('describes a file', () => {
	expect(fileLabel({ size: 92160, extension: 'pdf' })).toBe('PDF, 90 KB');
	expect(fileLabel({ size: 3 * 1024 * 1024, extension: '' })).toBe('3.0 MB');
	expect(fileLabel(undefined)).toBe('');
});

describe('filesOnRequest', () => {
	it('lists each gated file once and never links to it', () => {
		const gated = {
			kind: 'certificationDocument',
			target: { dest: 'document' },
			document: { access: 'request', request_id: 'r1' }
		};
		const open = { ...file, document: { size: 1 } };
		expect(filesOnRequest([{ items: [gated, open] }, { items: [gated] }, {}])).toEqual([gated]);
		expect(tileHref(gated)).toBeNull();
	});
});

it('a section of one sort of entry gets its own layout, unless the author chose one', () => {
	const items = [{ kind: 'question' }, { kind: 'question' }];
	expect(sectionLayout({ items })).toBe('question');
	expect(sectionLayout({ items: [{ kind: 'text' }] })).toBe('text');
	expect(sectionLayout({ items, layout: 'grid' })).toBe('grid');
	expect(sectionLayout({ items: [...items, { kind: 'update' }] })).toBe('grid');
});

it('groups controls by theme, the ones without a theme last', () => {
	const items = ['', 'Protect', 'Detect', 'Protect '].map((theme) => ({ target: { theme } }));
	expect(controlsByTheme(items).map((t) => [t.theme, t.items.length])).toEqual([
		['Protect', 2],
		['Detect', 1],
		['', 1]
	]);
});

it('picking controls copies the name only, of active ones, once', () => {
	const row = {
		status: 'active',
		csf_function: 'Protect',
		category: 'Technical',
		observation: 'x'
	};
	const found = controlsFrom(
		[
			{ ...row, id: '1', name: 'MFA' },
			{ ...row, id: '2', name: 'mfa ' },
			{ ...row, id: '3', name: 'Logging', csf_function: null },
			{ ...row, id: '4', name: 'Planned', status: 'to_do' },
			{ ...row, id: '5', name: 'Known' }
		],
		['known'],
		(label) => label.toUpperCase()
	);
	expect(found.map((i) => [i.title, i.description, i.target])).toEqual([
		['MFA', '', { theme: 'PROTECT', control: '1' }],
		['Logging', '', { theme: 'TECHNICAL', control: '3' }]
	]);
});

it('names the controls about to become public', () => {
	const page = (...titles: string[]) => [
		{ items: [...titles.map((title) => ({ kind: 'control', title })), { kind: 'question' }] }
	];
	expect(newControlNames(page('MFA'), page('MFA ', 'Backups', 'Backups'))).toEqual(['Backups']);
	expect(newControlNames(page('MFA'), page('MFA with Acme'))).toEqual(['MFA with Acme']);
	expect(newControlNames([], page('MFA'))).toEqual(['MFA']);
	expect(newControlNames(page('MFA'), page())).toEqual([]);
});

it('folds long sections only', () => {
	expect(foldedItems(Array(10).fill({}))).toHaveLength(10);
	expect(foldedItems(Array(11).fill({}))).toHaveLength(8);
});

it('updates are shown latest first', () => {
	const items = ['2026-01-05', '2026-12-01', '2025-07-01'].map((date) => ({ target: { date } }));
	expect(latestFirst(items).map((i) => i.target.date)).toEqual([
		'2026-12-01',
		'2026-01-05',
		'2025-07-01'
	]);
});

it('importing subprocessors merges a company seen in several processings', () => {
	const found = subprocessorsFrom(
		[
			{ entity: { str: 'Hosting Co' }, country: 'FR', description: '' },
			{ entity: { str: 'Hosting Co' }, country: 'DE', description: 'Hosting' },
			{ entity: { str: 'Hosting Co' }, country: 'FR', description: 'Other' },
			{ entity: null, name: 'Mailer', country: 'not a code' },
			{ entity: null, name: null, country: 'FR' },
			{ entity: { str: 'Known' }, country: 'FR' }
		],
		['known '],
		'en'
	);
	expect(found.map((i) => [i.title, i.target.purpose, i.target.location])).toEqual([
		['Hosting Co', 'Hosting', 'France, Germany'],
		['Mailer', '', 'not a code']
	]);
});
