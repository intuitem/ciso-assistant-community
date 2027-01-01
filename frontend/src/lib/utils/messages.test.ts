import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

// Callers pass the same parameters to every locale, so a translation may only
// use parameters its English base message declares. A translation that invents
// one (a local plural suffix, a typo, a renamed parameter) prints that
// placeholder verbatim instead of the value.

const MESSAGES_DIR = join(process.cwd(), 'messages');
const PLACEHOLDER = /\{(\w+)\}/g;
const INPUT = /^input (\w+)$/;
const ENGLISH_ONLY = new Set(['plural']);

type Message = string | Message[] | { [key: string]: Message };
type Catalogue = { [key: string]: Message };

function parameters(message: Message, found = new Set<string>()): Set<string> {
	if (typeof message === 'string') {
		for (const match of message.matchAll(PLACEHOLDER)) found.add(match[1]);
		return found;
	}
	if (Array.isArray(message)) {
		for (const variant of message) parameters(variant, found);
		return found;
	}
	for (const [key, value] of Object.entries(message)) {
		if (key === 'declarations' && Array.isArray(value)) {
			// ICU messages declare their inputs here instead of interpolating them.
			for (const declaration of value) {
				const input = INPUT.exec(String(declaration));
				if (input) found.add(input[1]);
			}
		} else if (key !== 'selectors') {
			parameters(value, found);
		}
	}
	return found;
}

function readCatalogue(locale: string): Catalogue {
	return JSON.parse(readFileSync(join(MESSAGES_DIR, `${locale}.json`), 'utf8'));
}

const base = readCatalogue('en');
const locales = readdirSync(MESSAGES_DIR)
	.filter((file) => file.endsWith('.json') && file !== 'en.json')
	.map((file) => file.slice(0, -'.json'.length))
	.sort();

describe('translated messages', () => {
	it.each(locales)(
		'%s uses only parameters the English message declares, minus English suffixes',
		(locale) => {
			const catalogue = readCatalogue(locale);
			const unknown: string[] = [];
			for (const [key, message] of Object.entries(catalogue)) {
				if (!(key in base)) continue;
				const declared = parameters(base[key]);
				const extra = [...parameters(message)].filter(
					(name) => !declared.has(name) || ENGLISH_ONLY.has(name)
				);
				if (extra.length > 0) unknown.push(`${key}: ${extra.join(', ')}`);
			}
			expect(unknown).toEqual([]);
		}
	);

	it.each(locales)('%s has no over-escaped newline or quote', (locale) => {
		// A literal backslash is shown to the user as is.
		const overEscaped = Object.entries(readCatalogue(locale))
			.filter(([, message]) => JSON.stringify(message).includes('\\\\'))
			.map(([key]) => key);
		expect(overEscaped).toEqual([]);
	});
});
