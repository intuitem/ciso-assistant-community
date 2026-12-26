import { render } from '@testing-library/svelte';
import { describe, expect, it, vi } from 'vitest';
import MarkdownRenderer from './MarkdownRenderer.svelte';

// The generated translations are tens of MB: every message echoes its key instead.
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

function directions(content: string): string[] {
	const { container } = render(MarkdownRenderer, { props: { content } });
	return [...container.querySelectorAll('[dir]')].map(
		(element) => `${element.localName} ${element.getAttribute('dir')}`
	);
}

describe('MarkdownRenderer', () => {
	it.each([
		[
			'Arabic',
			'راجع https://example.com/ و`code()`.\n\n- بند.\n\n- TLS 1.2 (or later).\n\n> Checked by the team.'
		],
		[
			'Urdu',
			'دیکھیں https://example.com/ اور `code()`۔\n\n- نکتہ۔\n\n- TLS 1.2 (or later).\n\n> Checked by the team.'
		]
	])('gives each block of a text in %s its own direction', (_, content) => {
		// The paragraphs in the list and in the quote have none: the list and the quote go by them.
		expect(directions(content)).toEqual([
			'p auto',
			'a ltr',
			'code ltr',
			'ul auto',
			'blockquote auto'
		]);
	});

	it('lets a list go by an item that has a class', () => {
		expect(directions('<ul><li class="x"><p>بند.</p></li></ul>')).toEqual(['ul auto']);
	});

	it('leaves a text in another language alone', () => {
		expect(
			directions('See https://example.com/ and `code()`.\n\n- Item.\n\n> Checked by the team.')
		).toEqual([]);
	});
});
