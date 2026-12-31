import { describe, expect, it } from 'vitest';
import { EVIDENCE_NAME_MAX_LENGTH, evidenceNameFromFilename } from './evidenceName';

describe('evidenceNameFromFilename', () => {
	it.each([
		['report.v2.pdf', 'report.v2'],
		['.env', '.env'],
		['README', 'README'],
		['archive.tar.gz', 'archive.tar']
	])('turns %s into %s', (filename, expected) => {
		expect(evidenceNameFromFilename(filename)).toBe(expected);
	});

	it('caps the name at the schema limit without splitting a surrogate pair', () => {
		const stem = 'a'.repeat(EVIDENCE_NAME_MAX_LENGTH - 1) + '👍';
		expect(evidenceNameFromFilename(`${stem}bcd.pdf`)).toBe(stem);
	});
});
