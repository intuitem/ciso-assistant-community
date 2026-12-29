import { describe, expect, it } from 'vitest';
import {
	COLUMN_WIDTH,
	beginColumnResize,
	columnStyleWidth,
	columnWidth,
	parseColumnWidthState,
	resetColumnWidth,
	setColumnWidth,
	tableWidth
} from './column-resize';

describe('column resize', () => {
	const measured = { __select: 40.2, name: 300.6, status: 120 };

	it('starts from the columns as they are on screen', () => {
		const state = beginColumnResize(undefined, measured);

		expect(state.widths).toEqual({ __select: 40, name: 301, status: 120 });
		expect(state.base).toEqual(state.widths);
	});

	it('keeps the widths already set and measures only the new columns', () => {
		const saved = setColumnWidth(beginColumnResize(undefined, measured), 'name', 500);

		const state = beginColumnResize(saved, { ...measured, name: 480, owner: 210 });

		expect(state.widths).toEqual({ __select: 40, name: 500, status: 120, owner: 210 });
		expect(state.base).toEqual({ __select: 40, name: 301, status: 120, owner: 210 });
	});

	it('resizes one column and leaves the others as they are', () => {
		const from = beginColumnResize(undefined, measured);

		const state = setColumnWidth(from, 'name', 420.4);

		expect(state.widths).toEqual({ __select: 40, name: 420, status: 120 });
		expect(tableWidth(state, ['__select', 'name', 'status'])).toBe(580);
		expect(from.widths.name).toBe(301);
	});

	it('keeps a width within bounds', () => {
		const from = beginColumnResize(undefined, measured);

		expect(setColumnWidth(from, 'name', 3).widths.name).toBe(COLUMN_WIDTH.min);
		expect(setColumnWidth(from, 'name', 99_999).widths.name).toBe(COLUMN_WIDTH.max);
	});

	it('gives a column back its automatic width on reset', () => {
		let state = beginColumnResize(undefined, measured);
		state = setColumnWidth(state, 'name', 500);
		state = setColumnWidth(state, 'status', 200);

		const reset = resetColumnWidth(state, 'name');

		expect(reset?.widths).toEqual({ __select: 40, name: 301, status: 200 });
	});

	it('returns to the automatic layout once every column is reset', () => {
		const state = setColumnWidth(beginColumnResize(undefined, measured), 'name', 500);

		expect(resetColumnWidth(state, 'name')).toBeUndefined();
		expect(resetColumnWidth(undefined, 'name')).toBeUndefined();
	});

	it('keeps no width for a reset column that was never measured', () => {
		const state = setColumnWidth(beginColumnResize(undefined, measured), 'name', 500);
		const reset = resetColumnWidth(state, 'added_later');

		expect(reset).toEqual(state);
		expect(resetColumnWidth(reset, 'name')).toBeUndefined();
	});

	it('gives a column that was never measured a fallback width', () => {
		const state = beginColumnResize(undefined, measured);

		expect(columnWidth(state, 'added_later')).toBe(COLUMN_WIDTH.fallback);
		expect(tableWidth(state, ['name', 'added_later'])).toBe(301 + COLUMN_WIDTH.fallback);
	});

	it('leaves the last column without a width, to take the room left', () => {
		const state = beginColumnResize(undefined, measured);
		const columns = ['__select', 'name', 'status'];

		expect(columnStyleWidth(state, columns, 'name')).toBe('301px');
		expect(columnStyleWidth(state, columns, 'status')).toBeUndefined();
		expect(tableWidth(state, columns)).toBe(461);
	});

	it('reads a saved state and drops what is not a width', () => {
		expect(
			parseColumnWidthState({
				widths: { name: 500, status: 'wide', owner: 2, bad: Number.NaN },
				base: { name: 301 }
			})
		).toEqual({ widths: { name: 500, owner: COLUMN_WIDTH.min }, base: { name: 301 } });
		expect(parseColumnWidthState(undefined)).toBeUndefined();
		expect(parseColumnWidthState('500')).toBeUndefined();
		expect(parseColumnWidthState({ widths: {}, base: { name: 301 } })).toBeUndefined();
	});
});
