// Same limit as nameSchema in schemas.ts.
export const EVIDENCE_NAME_MAX_LENGTH = 200;

/** Default evidence name for an uploaded file: its name without the last extension. */
export function evidenceNameFromFilename(filename: string): string {
	const lastDot = filename.lastIndexOf('.');
	const stem = lastDot > 0 ? filename.slice(0, lastDot) : filename;
	// The cut may leave half of a surrogate pair at the end: drop it.
	return stem
		.trim()
		.slice(0, EVIDENCE_NAME_MAX_LENGTH)
		.replace(/[\uD800-\uDBFF]$/, '');
}
