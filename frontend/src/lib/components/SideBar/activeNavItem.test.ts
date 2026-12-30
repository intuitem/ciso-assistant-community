import { describe, expect, it } from 'vitest';
import { findActiveNavItem } from './activeNavItem.js';

const items = [
	{ href: '/' },
	{ href: '/applied-controls' },
	{ href: '/campaigns' },
	{ href: '/campaigns?kind=internal' },
	{ href: '/entities' },
	{ href: '/entities?kind=internal' },
	{ href: '/entities/graph' }
];
const active = (path: string) => findActiveNavItem(items, new URL(path, 'https://localhost'))?.href;

describe('findActiveNavItem', () => {
	it.each([
		['/', '/'],
		['/applied-controls', '/applied-controls'],
		['/applied-controls?status=active', '/applied-controls'],
		['/applied-controls/afa64e81-b045-4d27-87a1-6e89daa0b589', '/applied-controls'],
		['/applied-controls/afa64e81-b045-4d27-87a1-6e89daa0b589/edit', '/applied-controls'],
		['/campaigns', '/campaigns'],
		['/campaigns?kind=internal', '/campaigns?kind=internal'],
		['/entities/graph', '/entities/graph'],
		['/entities/graph?kind=internal', '/entities/graph']
	])('%s belongs to %s', (path, expected) => {
		expect(active(path)).toBe(expected);
	});

	it('matches whole path segments only', () => {
		expect(active('/applied-controls-archive')).toBeUndefined();
	});

	it('finds nothing for a page outside the menu', () => {
		expect(active('/my-profile')).toBeUndefined();
	});
});
