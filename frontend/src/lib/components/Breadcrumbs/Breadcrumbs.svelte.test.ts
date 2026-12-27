import { render } from '@testing-library/svelte';
import { flushSync } from 'svelte';
import { get } from 'svelte/store';
import { afterEach, expect, it, vi } from 'vitest';
import { page } from '$app/state';
import { breadcrumbs } from '#lib/utils/breadcrumbs.js';
import { pageTitle } from '#lib/utils/stores.js';
import Breadcrumbs from './Breadcrumbs.svelte';

vi.hoisted(() => {
	window.matchMedia ??= (() => ({
		matches: false,
		addEventListener: () => {},
		removeEventListener: () => {}
	})) as unknown as typeof window.matchMedia;
});

// The generated translations are tens of MB and take minutes to load here.
vi.mock('#paraglide/messages.js', () => {
	const messages: object = new Proxy(
		{},
		{
			has: (_, key) => typeof key === 'string' && key !== 'then',
			get: (_, key) => {
				if (typeof key !== 'string' || key === 'then') return undefined;
				return key === 'm' ? messages : () => key;
			}
		}
	);
	return messages;
});

const start = page.url;

afterEach(() => {
	(page as any).url = start;
});

function titleAt(path: string, label: string, href: string): string {
	(page as any).url = new URL(path, 'http://localhost');
	breadcrumbs.replace([{ label, href }]);
	render(Breadcrumbs);
	flushSync();
	return get(pageTitle);
}

it('does not take over the title of the page left behind', () => {
	expect(titleAt('/experimental', 'My audit', '/compliance-assessments/1')).toBe('Experimental');
});

it('keeps the label of the link that led to the page', () => {
	expect(titleAt('/experimental', 'Try it out', '/experimental')).toBe('Try it out');
	expect(titleAt('/entities/graph', 'Inspect', 'entities/graph/')).toBe('Inspect');
});
