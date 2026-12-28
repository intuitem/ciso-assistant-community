import { render, screen } from '@testing-library/svelte';
import { describe, expect, it, vi } from 'vitest';
import UsedMappingSets from './UsedMappingSets.svelte';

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

describe('UsedMappingSets', () => {
	it('names every mapping set in order, with its description when it has one', () => {
		render(UsedMappingSets, {
			props: {
				mappingSets: [
					{ id: '1', name: 'A <-> B', description: 'Check the scope first.' },
					{ id: '2', name: 'B <-> C', description: null }
				]
			}
		});
		const links = screen.getAllByRole('link');
		expect(links.map((link) => link.textContent)).toEqual(['A <-> B', 'B <-> C']);
		expect(links[0].getAttribute('href')).toBe('/requirement-mapping-sets/1');
		const text = screen.getByTestId('used-mapping-sets').textContent;
		expect(text).toContain('Check the scope first.');
		// MarkdownRenderer writes "--" for an empty text.
		expect(text).not.toContain('--');
	});

	it('shows nothing when no mapping is used', () => {
		render(UsedMappingSets, { props: { mappingSets: [] } });
		expect(screen.queryByTestId('used-mapping-sets')).toBeNull();
	});
});
