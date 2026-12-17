import { describe, expect, it } from 'vitest';
import { validationFlowActions } from './validationFlows';

const flow = (extra = {}) => ({
	status: 'submitted',
	origin: 'manual',
	can_decide: true,
	requester: { id: 'requester' },
	...extra
});

describe('validationFlowActions', () => {
	it('lets an approver drop a manual request only', () => {
		expect(validationFlowActions(flow(), 'approver')).toContain('drop');
		expect(validationFlowActions(flow({ origin: 'workflow' }), 'approver')).toEqual([
			'approve',
			'reject',
			'request_changes'
		]);
	});

	it('lets the requester drop either', () => {
		for (const origin of ['manual', 'workflow']) {
			expect(validationFlowActions(flow({ origin, can_decide: false }), 'requester')).toEqual([
				'drop'
			]);
		}
	});
});
