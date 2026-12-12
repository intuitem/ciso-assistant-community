import { describe, expect, it } from 'vitest';
import { matrixLayout } from './matrix';

describe('matrixLayout', () => {
	const matrix = { probability: ['P0', 'P1', 'P2'], impact: ['I0', 'I1'] };

	it('puts probability up and impact right by default', () => {
		const layout = matrixLayout(matrix, {});
		expect(layout.rowOrder).toEqual([2, 1, 0]);
		expect(layout.place(2, 1)).toEqual({ row: 0, col: 1 });
		expect(layout.cellAt(2, 1)).toEqual({ probability: 2, impact: 1 });
		expect([layout.rowAxis, layout.colAxis, layout.labelStandard]).toEqual([
			'probability',
			'impact',
			'ISO'
		]);
	});

	it('follows the swapped and flipped settings of the instance', () => {
		const layout = matrixLayout(matrix, {
			risk_matrix_swap_axes: true,
			risk_matrix_flip_vertical: true,
			risk_matrix_labels: 'EBIOS'
		});
		expect(layout.rowNames).toEqual(['I0', 'I1']);
		expect(layout.rowOrder).toEqual([0, 1]);
		expect(layout.place(2, 1)).toEqual({ row: 1, col: 2 });
		expect(layout.cellAt(1, 2)).toEqual({ probability: 2, impact: 1 });
		expect(layout.labelStandard).toBe('EBIOS');
	});
});
