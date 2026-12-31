import { describe, expect, it } from 'vitest';
import { m } from '#paraglide/messages.js';
import { deckExportError, pptxTemplateError } from './pptxTemplate';

describe('PowerPoint template failures', () => {
	it('names the slide and the problem', () => {
		const message = pptxTemplateError({
			error: 'pptxTemplateInvalid',
			problem: 'unknownVariable',
			slide: 3
		});
		expect(message).toContain('3');
		expect(message).toContain(m.pptxProblemUnknownVariable());
	});

	it('names everything the file was refused for', () => {
		const message = pptxTemplateError({
			error: 'pptxTemplateRejected',
			reasons: ['macros', 'externalContent']
		});
		expect(message).toContain(m.pptxReasonMacros());
		expect(message).toContain(m.pptxReasonExternalContent());
	});

	it('leaves other errors to the caller', async () => {
		expect(pptxTemplateError({ error: 'Permission denied' })).toBeUndefined();
		expect(pptxTemplateError(null)).toBeUndefined();
		expect(await deckExportError(new Response('<html>'))).toBe(
			'Error fetching the PowerPoint file'
		);
	});
});
