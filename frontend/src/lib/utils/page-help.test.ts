import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { getPageHelp, PAGE_HELP } from './page-help';

const read = (...path: string[]) => readFileSync(join(process.cwd(), ...path), 'utf-8');
const catalogues = ['en', 'fr'].map((locale) => JSON.parse(read('messages', `${locale}.json`)));

const sources = readdirSync(join(process.cwd(), 'src'), { recursive: true, encoding: 'utf-8' })
	.filter((file) => file.endsWith('.svelte') || file.endsWith('navData.ts'))
	.map((file) => read('src', file))
	.join('\n');

describe('page explanations', () => {
	it.each(Object.entries(PAGE_HELP))('%s has its strings and its documentation', (_, help) => {
		const keys = ['What', 'When', 'First'].map((part) => `pageHelp${help.key}${part}`);
		if (help.addModel) keys.push(`pageHelp${help.key}FirstReader`);
		keys.push(...(help.tour ?? []).map((_, i) => `pageTour${help.key}${i + 1}`));
		for (const catalogue of catalogues) {
			for (const key of keys) expect(catalogue[key], key).toBeTruthy();
		}
		expect(existsSync(join(process.cwd(), '../product-docs/concepts', `${help.docs}.md`))).toBe(
			true
		);
	});

	it.each(Object.values(PAGE_HELP).flatMap((help) => help.tour ?? []))(
		'%s, shown by a tour, is still in the app',
		(selector) => {
			const id = selector.match(/^#([\w-]+)$/)?.[1];
			const testId = selector.match(/^\[data-testid="([\w-]+)"\]$/)?.[1];
			// Menu entries take their id from their name.
			const found = id
				? sources.includes(`id="${id}"`) || sources.includes(`name: '${id}'`)
				: sources.includes(`data-testid="${testId}"`);
			expect(found).toBe(true);
		}
	);

	it('matches list and detail pages', () => {
		const id = '0f8fad5b-d9cb-469f-a165-70867728950e';
		expect(getPageHelp('/assets')?.key).toBe('Assets');
		expect(getPageHelp('/assets/')?.key).toBe('Assets');
		expect(getPageHelp(`/risk-assessments/${id}`)?.key).toBe('RiskAssessment');
		expect(getPageHelp(`/risk-assessments/${id}/edit`)).toBeUndefined();
		expect(getPageHelp('/')).toBeUndefined();
	});
});
