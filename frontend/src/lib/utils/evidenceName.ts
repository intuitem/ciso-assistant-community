// Same limit as nameSchema in schemas.ts.
export const EVIDENCE_NAME_MAX_LENGTH = 200;

/** Default evidence name for an uploaded file: its name without the last extension. */
export function evidenceNameFromFilename(filename: string): string {
	const lastDot = filename.lastIndexOf('.');
	const stem = lastDot > 0 ? filename.slice(0, lastDot) : filename;
	// Array.from keeps surrogate pairs whole.
	return Array.from(stem).slice(0, EVIDENCE_NAME_MAX_LENGTH).join('');
}
