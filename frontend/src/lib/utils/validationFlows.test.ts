import { describe, expect, it } from 'vitest';
import { activeStageId, validationFlowActions } from './validationFlows';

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

describe('activeStageId', () => {
	it('names the stage being decided, if any', () => {
		const stages = [
			{ id: 'one', status: 'accepted' },
			{ id: 'two', status: 'active' }
		];
		expect(activeStageId({ stages })).toBe('two');
		expect(activeStageId({ stages: [stages[0]] })).toBe('');
		expect(activeStageId({})).toBe('');
	});
});
