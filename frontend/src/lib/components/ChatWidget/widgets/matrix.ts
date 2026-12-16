import type { RiskMatrixWidget } from '../types';

/** How a matrix is drawn on this instance: which axis goes where, in which order. */
export interface MatrixLayout {
	rowNames: string[];
	colNames: string[];
	/** row indexes, top to bottom */
	rowOrder: number[];
	rowAxis: 'probability' | 'impact';
	colAxis: 'probability' | 'impact';
	/** suffix of the axis title message: the instance's label standard */
	labelStandard: string;
	/** the grid cell drawn at a row index and a column */
	cellAt(row: number, col: number): { probability: number; impact: number };
	/** where a grid cell is drawn: row from the top, column from the left */
	place(probability: number, impact: number): { row: number; col: number };
}

/**
 * The instance's own matrix conventions, as on the risk assessment pages:
 * by default probability goes up and impact goes right.
 */
export function matrixLayout(
	widget: Pick<RiskMatrixWidget, 'probability' | 'impact'>,
	settings: Record<string, any> | undefined | null
): MatrixLayout {
	const swapAxes = Boolean(settings?.risk_matrix_swap_axes);
	const flipVertical = Boolean(settings?.risk_matrix_flip_vertical);
	const rowNames = swapAxes ? widget.impact : widget.probability;
	const colNames = swapAxes ? widget.probability : widget.impact;
	const ascending = rowNames.map((_, index) => index);
	const rowOrder = flipVertical ? ascending : ascending.reverse();
	return {
		rowNames,
		colNames,
		rowOrder,
		rowAxis: swapAxes ? 'impact' : 'probability',
		colAxis: swapAxes ? 'probability' : 'impact',
		labelStandard: String(settings?.risk_matrix_labels ?? 'ISO'),
		cellAt: (row, col) =>
			swapAxes ? { probability: col, impact: row } : { probability: row, impact: col },
		place: (probability, impact) => ({
			row: rowOrder.indexOf(swapAxes ? impact : probability),
			col: swapAxes ? probability : impact
		})
	};
}
