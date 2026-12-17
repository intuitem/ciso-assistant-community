import { describe, expect, it, vi } from 'vitest';

// every value "translates" to a marked copy, so a test sees what was translated
vi.mock('#lib/utils/i18n.js', () => ({
	safeTranslate: (value: string) => `t(${value})`
}));

import { valueLabel } from './labels';

describe('valueLabel', () => {
	it('translates the labels of choice fields', () => {
		expect(valueLabel('status', 'To do')).toBe('t(To do)');
		expect(valueLabel('result', 'Compliant')).toBe('t(Compliant)');
	});

	it('shows names, dates and ranks as they are', () => {
		// a domain named like a message key is still a name
		expect(valueLabel('folder', 'NO')).toBe('NO');
		expect(valueLabel('entity', 'Yes Ltd')).toBe('Yes Ltd');
		expect(valueLabel('supports', 'Active')).toBe('Active');
		expect(valueLabel('current_risk_level', 'High')).toBe('High');
		expect(valueLabel('eta', '2026-12-26')).toBe('2026-12-26');
		expect(valueLabel('priority', 'P2')).toBe('P2');
	});
});
