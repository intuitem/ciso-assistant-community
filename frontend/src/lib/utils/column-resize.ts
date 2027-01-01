/**
 * Column widths a user gave a table by dragging its header edges, as the
 * Control Plan does. A table is left to its automatic layout until a first
 * resize: its columns are then measured, and from there every one has a width
 * of its own, so that resizing one leaves the others as they are.
 */

export const COLUMN_WIDTH = {
	min: 40,
	max: 1200,
	/** One arrow key press on a focused handle. */
	step: 16,
	/** A column shown after the others were measured. */
	fallback: 160
} as const;

export interface ColumnWidthState {
	/** Width of each column, in pixels. */
	widths: Record<string, number>;
	/** Width each column had in the automatic layout: what a reset gives back. */
	base: Record<string, number>;
}

export function clampColumnWidth(width: number): number {
	return Math.min(COLUMN_WIDTH.max, Math.max(COLUMN_WIDTH.min, Math.round(width)));
}

/** The state a resize starts from: the saved one, completed with the columns measured now. */
export function beginColumnResize(
	state: ColumnWidthState | undefined,
	measured: Record<string, number>
): ColumnWidthState {
	const widths = { ...state?.widths };
	const base = { ...state?.base };
	for (const [column, width] of Object.entries(measured)) {
		if (column in widths) continue;
		widths[column] = base[column] = clampColumnWidth(width);
	}
	return { widths, base };
}

export function setColumnWidth(
	state: ColumnWidthState,
	column: string,
	width: number
): ColumnWidthState {
	return { ...state, widths: { ...state.widths, [column]: clampColumnWidth(width) } };
}

/**
 * Give a column back the width it had in the automatic layout. Once every
 * column is back to it, nothing is left to keep: the table returns to its
 * automatic layout.
 */
export function resetColumnWidth(
	state: ColumnWidthState | undefined,
	column: string
): ColumnWidthState | undefined {
	if (!state) return undefined;
	const widths = { ...state.widths };
	if (column in state.base) widths[column] = state.base[column];
	else delete widths[column];
	const untouched = Object.keys(widths).every((key) => widths[key] === state.base[key]);
	return untouched ? undefined : { ...state, widths };
}

export function columnWidth(state: ColumnWidthState, column: string): number {
	return state.widths[column] ?? COLUMN_WIDTH.fallback;
}

/**
 * Width to set on a column. The last one has none: it takes what is left, so
 * that it widens to the table's right edge when the columns do not fill it
 * (the table is at least as wide as its box), and has its own width otherwise.
 */
export function columnStyleWidth(
	state: ColumnWidthState,
	columns: string[],
	column: string
): string | undefined {
	return column === columns[columns.length - 1] ? undefined : `${columnWidth(state, column)}px`;
}

/** Width of the table: the sum of its columns, so that none is stretched or squeezed. */
export function tableWidth(state: ColumnWidthState, columns: string[]): number {
	return columns.reduce((total, column) => total + columnWidth(state, column), 0);
}

/** Read a saved state, dropping whatever is not a usable width. */
export function parseColumnWidthState(value: unknown): ColumnWidthState | undefined {
	if (typeof value !== 'object' || value === null) return undefined;
	const read = (record: unknown) => {
		const out: Record<string, number> = {};
		if (typeof record !== 'object' || record === null) return out;
		for (const [column, width] of Object.entries(record)) {
			if (typeof width === 'number' && Number.isFinite(width)) {
				out[column] = clampColumnWidth(width);
			}
		}
		return out;
	};
	const widths = read((value as Record<string, unknown>).widths);
	const base = read((value as Record<string, unknown>).base);
	return Object.keys(widths).length > 0 ? { widths, base } : undefined;
}
