import { safeTranslate } from '#lib/utils/i18n.js';
import { m } from '#paraglide/messages.js';

type Counts = Record<string, number>;

export interface SecurityOverview {
	counts: Counts;
	tiers: { id: string; name: string; hexcolor: string }[];
	/** Per tier id, or `not_qualified` and `tier_not_visible`. */
	domains: { id: string | null; name: string | null; counts: Counts }[];
	/** Per tier id, then per step of the way. */
	progress: Record<string, Counts>;
}

export interface Reason {
	code: string;
	count?: number;
	days?: number;
}

export interface ProjectRow {
	id: string;
	name: string;
	folder: { id: string; str: string } | null;
	tier: { name: string; hexcolor: string } | null;
	/** null when the reader's access does not tell. */
	situation: keyof typeof SITUATIONS | null;
	reasons: Reason[];
	progress: { done: number; total: number } | null;
	/** Without a percentage when nobody has looked at any requirement yet, or when none
	 * counts. Null without an audit; no `audits` when that cannot be told. */
	compliance: { applicable: number; percent: number | null; audits: string[] } | null;
	issues: { findings: number; risks: number; assessed: boolean; no_tolerance: boolean };
	next: {
		kind: 'qualify' | 'start' | 'step' | 'approval' | 'issues';
		title?: string;
		approvers?: string[];
		since?: string;
	} | null;
}

export const SITUATIONS = {
	act_now: {
		label: m.projectActNow,
		hint: m.projectActNowHint,
		icon: 'fa-circle-exclamation',
		color: 'text-error-700-300'
	},
	to_decide: {
		label: m.projectToDecide,
		hint: m.projectToDecideHint,
		icon: 'fa-gavel',
		color: 'text-primary-700-300'
	},
	at_risk: {
		label: m.atRisk,
		hint: m.projectAtRiskHint,
		icon: 'fa-clock',
		color: 'text-warning-700-300'
	},
	on_track: {
		label: m.projectOnTrack,
		hint: m.projectOnTrackHint,
		icon: 'fa-circle-check',
		color: 'text-success-700-300'
	}
};

interface Segment {
	key: string;
	label: string;
	color: string;
}

interface Row {
	label: string;
	counts: Counts;
	/** Where the bar's segment leads; undefined when no list can show it. */
	href: (key: string) => string | undefined;
}

/** The page's own table, on the projects behind a figure. */
export function projectsHref(query: { status?: string; tier?: string; domain?: string } = {}) {
	const params = new URLSearchParams();
	if (query.status) params.set('security_status', query.status);
	if (query.tier) params.set('main_asset__security_tier', query.tier);
	if (query.domain) params.set('folder', query.domain);
	return `/projects/security?${params}`;
}

function tierRows({ domains }: SecurityOverview): Row[] {
	const total: Counts = {};
	for (const { counts } of domains)
		for (const [key, count] of Object.entries(counts)) total[key] = (total[key] ?? 0) + count;
	const href = (domain?: string) => (key: string) =>
		projectsHref(
			['not_qualified', 'tier_not_visible'].includes(key)
				? { status: key, domain }
				: { tier: key, domain }
		);
	return [
		...(domains.length > 1 ? [{ label: m.allDomains(), counts: total, href: href() }] : []),
		...domains.map(({ id, name, counts }) => ({
			label: name ?? '--',
			counts,
			href: id ? href(id) : () => undefined
		}))
	];
}

function stacked(rows: Row[], segments: Segment[]) {
	// ECharts draws a horizontal category axis bottom-up.
	const drawn = [...rows].reverse();
	const used = segments.filter(({ key }) => rows.some(({ counts }) => counts[key]));
	return {
		categories: drawn.map(({ label }) => label),
		series: used.map(({ key, label }) => ({
			name: label,
			data: drawn.map(({ counts }) => counts[key] || null)
		})),
		colors: used.map(({ color }) => color),
		hrefAt: (row: number, segment: number) => drawn[row].href(used[segment].key)
	};
}

export function tierChart(overview: SecurityOverview) {
	return stacked(tierRows(overview), [
		...overview.tiers.map(({ id, name, hexcolor }) => ({
			key: id,
			label: safeTranslate(name),
			color: hexcolor
		})),
		{ key: 'not_qualified', label: m.projectsNotQualified(), color: '#cbd5e1' },
		{ key: 'tier_not_visible', label: m.tierNotVisible(), color: '#94a3b8' }
	]);
}

export function progressChart({ tiers, progress }: SecurityOverview) {
	return stacked(
		tiers
			.filter(({ id }) => progress[id])
			.map(({ id, name }) => ({
				label: safeTranslate(name),
				counts: progress[id],
				href: (status) => projectsHref({ status, tier: id })
			})),
		[
			{ key: 'not_started', label: m.notStarted(), color: '#d5dae3' },
			{ key: 'in_progress', label: m.inProgress(), color: '#b9b4f5' },
			{ key: 'waiting', label: m.approvalPending(), color: '#7b6df0' },
			{ key: 'done', label: m.allStepsDone(), color: '#3f2fb0' }
		]
	);
}

export function reasonLabel({ code, count = 0, days = 0 }: Reason): string {
	switch (code) {
		case 'live_without_sign_off':
			return m.liveWithoutSignOff();
		case 'live_with_issues':
			return m.liveWithSeriousIssues();
		case 'approval_waiting':
			return m.approvalPending();
		case 'not_qualified':
			return m.projectsNotQualified();
		case 'not_started':
			return m.securityStepsNotStarted();
		case 'all_steps_done':
			return m.allStepsDone();
		case 'left':
			return m.securityStepsLeft({ count });
		case 'due':
			if (days === 0) return m.projectDueToday();
			return days > 0 ? m.projectDueIn({ count: days }) : m.projectLateBy({ count: -days });
		default:
			return safeTranslate(code);
	}
}

/** What the linked work says; a gap is never reported as "none". */
export function issueLabels({ findings, risks, assessed, no_tolerance }: ProjectRow['issues']) {
	const labels = [
		...(findings ? [m.seriousFindings({ count: findings })] : []),
		...(risks ? [m.risksAboveTolerance({ count: risks })] : []),
		...(no_tolerance ? [m.riskToleranceNotSet()] : [])
	];
	if (labels.length) return labels;
	return [assessed ? m.none() : m.notAssessed()];
}

export function daysSince(since: string): number {
	return Math.max(0, Math.floor((Date.now() - new Date(since).getTime()) / 86_400_000));
}
