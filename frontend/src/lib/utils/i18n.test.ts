import { describe, it, expect, afterAll, afterEach } from 'vitest';

import { baseLocale, overwriteGetLocale } from '#paraglide/runtime.js';
import { safeTranslate, setUseRiskCategoryLabel, translateChoiceLabel } from './i18n';

describe('use_risk_category_label wording swap', () => {
	afterEach(() => {
		setUseRiskCategoryLabel(false);
	});

	it('translates qualification keys normally by default', () => {
		expect(safeTranslate('qualifications')).toBe('Qualifications');
		expect(safeTranslate('qualification')).toBe('Qualification');
	});

	it('swaps qualification wording for risk category when enabled', () => {
		setUseRiskCategoryLabel(true);
		expect(safeTranslate('qualifications')).toBe('Risk categories');
		expect(safeTranslate('qualification')).toBe('Risk category');
		expect(safeTranslate('noQualificationsData')).toBe('No risk categories found on incidents');
	});

	it('leaves unrelated keys untouched when enabled', () => {
		setUseRiskCategoryLabel(true);
		expect(safeTranslate('threats')).toBe('Threats');
	});

	it('reverts to qualification wording when disabled again', () => {
		setUseRiskCategoryLabel(true);
		setUseRiskCategoryLabel(false);
		expect(safeTranslate('qualifications')).toBe('Qualifications');
	});
});

describe('detail view field labels', () => {
	// The labels are built from the field names of the API.
	it.each([
		['target_type', 'Object type'],
		['is_breached', 'Breached'],
		['committed_eta', 'Committed date'],
		['committed_at', 'Commitment taken at'],
		['is_current', 'Current'],
		['is_derived', 'Calculated'],
		['inputs', 'Inputs'],
		['asset_ref_id', 'Asset ID'],
		['notes', 'Notes']
	])('names %s', (field, label) => {
		expect(safeTranslate(field)).toBe(label);
	});
});

describe('translateChoiceLabel', () => {
	afterAll(() => {
		overwriteGetLocale(() => baseLocale);
	});

	it('prefers the key derived from the value over the one derived from the label', () => {
		// Both resolve; the value is the key tables and detail views use.
		expect(translateChoiceLabel('Other', 'privacy_other')).toBe('Other (Specify in Description)');
	});

	it('falls back to the label when the value has no message key', () => {
		expect(translateChoiceLabel('France', 'FR')).toBe('France');
	});

	it('falls back to the label for a non-string value', () => {
		expect(translateChoiceLabel('Critical', 1)).toBe('Critical');
	});

	it('returns the label untouched when neither has a message key', () => {
		expect(translateChoiceLabel('Acme Corp', 'b3f1c0de-0000-4000-8000-000000000000')).toBe(
			'Acme Corp'
		);
	});

	it('translates privacy choices, whose keys follow the value and not the label', () => {
		overwriteGetLocale(() => 'nl');
		// The English label from the choice endpoint has no message key, so a
		// label-only lookup left these dropdowns untranslated.
		expect(translateChoiceLabel('Unauthorized Disclosure', 'privacy_unauthorized_disclosure')).toBe(
			'Ongeoorloofde openbaarmaking'
		);
		expect(translateChoiceLabel('Destruction', 'privacy_destruction')).toBe('Vernietiging');
		expect(translateChoiceLabel('Authority Notified', 'privacy_authority_notified')).toBe(
			'Autoriteit geïnformeerd'
		);
	});
});

describe('slash-separated choice labels', () => {
	afterAll(() => {
		overwriteGetLocale(() => baseLocale);
	});

	it('renders the same full label by label and by value', () => {
		overwriteGetLocale(() => 'fr');
		// Forms, tables and detail views translate the label; filters translate the value.
		expect(safeTranslate('Company culture / communication')).toBe(
			"Culture d'entreprise / communication"
		);
		expect(translateChoiceLabel('Company culture / communication', 'companyCulture')).toBe(
			"Culture d'entreprise / communication"
		);
	});

	it('prefers a whole-label message over translating each part', () => {
		overwriteGetLocale(() => 'fr');
		expect(safeTranslate('Observation / sensitive point')).toBe('Observation / point sensible');
	});
});

describe('keys that differ only by case', () => {
	it('resolves permission codenames and upper-case values to the one message', () => {
		expect(safeTranslate('add_tasktemplate')).toBe('Add task');
		expect(safeTranslate('view_ebiosrmstudy')).toBe('View EBIOS RM study');
		expect(safeTranslate('DOMAIN')).toBe('Domain');
		expect(safeTranslate('YES')).toBe('✅');
		expect(safeTranslate('NO')).toBe('❌');
	});

	it('never carry the same English text twice', async () => {
		const en: Record<string, unknown> = (await import('../../../messages/en.json')).default;
		const seen = new Map<string, string>();
		const twins = Object.keys(en).filter((key) => {
			const id = `${key.toLowerCase()}\u0000${en[key]}`;
			if (seen.has(id)) return true;
			seen.set(id, key);
			return false;
		});
		expect(twins).toEqual([]);
	});
});
