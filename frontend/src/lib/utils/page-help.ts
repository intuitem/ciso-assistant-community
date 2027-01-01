import { m } from '#paraglide/messages.js';
import { driver } from 'driver.js';

export type Experience = 'new' | 'basics' | 'expert';

export interface PageHelp {
	/** Names the strings: `pageHelp<Key>What`, `When`, `First` and `pageTour<Key>1..n`. */
	key: string;
	/** Page of the online documentation, a file of `product-docs/concepts`. */
	docs: string;
	/** What each step of the tour points at. */
	tour?: string[];
}

export const DOCS_URL = 'https://intuitem.gitbook.io/ciso-assistant/concepts/';

/**
 * A change to one of these pages also updates its strings in `en.json` and `fr.json`.
 * `page-help.test.ts` fails on a missing string, documentation page or tour target.
 */
export const PAGE_HELP: Record<string, PageHelp> = {
	'/folders': { key: 'Domains', docs: 'domains' },
	'/perimeters': { key: 'Perimeters', docs: 'perimeters' },
	'/assets': { key: 'Assets', docs: 'assets' },
	'/applied-controls': { key: 'AppliedControls', docs: 'applied-controls' },
	'/risk-assessments': { key: 'RiskAssessments', docs: 'risk-assessments' },
	'/risk-assessments/[id]': {
		key: 'RiskAssessment',
		docs: 'risk-assessments',
		tour: [
			'[data-testid="risk-matrix-field-value"]',
			'[data-testid="add-risk-scenario-button"]',
			'[data-testid="risk-scenarios-card"]',
			'[data-testid="risk-matrix-card"]',
			'[data-testid="action-plan-button"]'
		]
	},
	'/risk-scenarios': { key: 'RiskScenarios', docs: 'risk-assessments' },
	'/compliance-assessments': { key: 'Audits', docs: 'audits' },
	'/evidences': { key: 'Evidences', docs: 'evidence' },
	'/entities': {
		key: 'Entities',
		docs: 'third-party-risk',
		tour: ['#add-button', '#solutions', '#entityAssessments']
	},
	'/solutions': { key: 'Solutions', docs: 'third-party-risk' },
	'/entity-assessments': { key: 'EntityAssessments', docs: 'third-party-risk' },
	'/presets': { key: 'Presets', docs: 'journeys' },
	'/journeys/[id]': { key: 'Journey', docs: 'journeys' }
};

const UUID = /[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}/;

export function getPageHelp(pathname: string): PageHelp | undefined {
	return PAGE_HELP[pathname.replace(UUID, '[id]').replace(/\/$/, '')];
}

const text = (key: string): string => (m as unknown as Record<string, () => string>)[key]();

export const helpText = (help: PageHelp, part: 'What' | 'When' | 'First') =>
	text(`pageHelp${help.key}${part}`);

export function startTour(help: PageHelp) {
	const steps = (help.tour ?? [])
		.map((element, i) => ({
			element,
			popover: { description: text(`pageTour${help.key}${i + 1}`) }
		}))
		// Skip what this user cannot see: no permission, collapsed menu, closed drawer.
		.filter(({ element }) => {
			const target = document.querySelector(element);
			return target && !target.closest('[inert]') && target.getClientRects().length > 0;
		});
	driver({
		steps,
		showProgress: true,
		progressText: '{{current}} / {{total}}',
		nextBtnText: m.next(),
		prevBtnText: m.previous(),
		doneBtnText: m.done(),
		popoverClass: 'custom-driver-theme'
	}).drive();
}
