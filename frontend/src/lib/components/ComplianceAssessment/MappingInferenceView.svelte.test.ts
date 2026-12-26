import { render } from '@testing-library/svelte';
import { describe, expect, it, vi } from 'vitest';
import MappingInferenceView from './MappingInferenceView.svelte';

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

const source = (str: string, annotation?: string) => ({
	id: null,
	str,
	is_scored: false,
	coverage: 'full' as const,
	annotation
});

function rows(mappingInference: Record<string, unknown>): string[] {
	const { container } = render(MappingInferenceView, {
		props: { mappingInference: { result: 'compliant', ...mappingInference } as never }
	});
	return [...container.querySelectorAll('li')].map((row) => row.textContent ?? '');
}

describe('MappingInferenceView', () => {
	it('shows each source with the annotation of its own link only', () => {
		const [annotated, plain] = rows({
			annotation: 'Shared note',
			source_requirement_assessments: {
				'urn:a': source('Source A', 'Note A'),
				'urn:b': source('Source B')
			}
		});
		expect(annotated).toContain('Note A');
		expect(plain).toContain('Source B');
		expect(plain).not.toMatch(/annotationColon|note/i);
	});

	it('shows the annotation next to the single source of the older format', () => {
		const [only] = rows({
			annotation: 'Shared note',
			source_requirement_assessment: source('Source A')
		});
		expect(only).toContain('Shared note');
	});
});
