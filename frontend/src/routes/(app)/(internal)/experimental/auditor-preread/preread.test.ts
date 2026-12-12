import { describe, expect, it } from 'vitest';
import {
	interviewPlan,
	requestList,
	sectionOf,
	requestListTsv,
	sessionPlan,
	gate,
	interviewQueue,
	type PrereadItem,
	type Rehearsal
} from './preread';

const item = (ref: string, readiness: PrereadItem['readiness'], who: string[]): PrereadItem => ({
	id: ref,
	urn_suffix: ref.toLowerCase(),
	ref_id: ref,
	name: `Req ${ref}`,
	result: 'compliant',
	status: 'done',
	guidance: {
		questions: [{ id: 'q1', stage: 2, text: 'q' }],
		requests: [{ id: 'r1', label: `Rec\t${ref}`, kind: 'record', fresh_days: 400 }],
		sampling: [],
		interviewees: who,
		pitfalls: []
	},
	evidences: [],
	applied_controls: [],
	findings: [],
	prior_findings: [],
	filed: {},
	set_aside: {},
	guide_key: null,
	readiness,
	reasons: []
});

describe('auditor pre-read lists', () => {
	const items = [
		item('A.1', 'ready', ['hr']),
		item('A.2', 'gap', ['hr', 'ciso']),
		item('A.3', 'excluded', ['hr'])
	];

	it('orders requests worst first and drops excluded requirements', () => {
		expect(requestList(items).map((r) => r.items[0].ref_id)).toEqual(['A.2', 'A.1']);
	});

	it('reads a request as to confirm when the requirement holds unpaired evidence', () => {
		const held = item('A.4', 'to_confirm', []);
		held.evidences = [{ id: 'e1', name: 'Our access review' } as PrereadItem['evidences'][number]];
		const [row] = requestList([held]);
		expect(row.toConfirm).toBe(true);
		expect(requestListTsv([row]).split('\n')[1]).toMatch(/\tto confirm$/);
		expect(requestList([item('A.5', 'gap', [])])[0].toConfirm).toBe(false);
	});

	it('groups by interviewee, busiest first', () => {
		expect(interviewPlan(items).map(([who, rs]) => [who, rs.length])).toEqual([
			['hr', 2],
			['ciso', 1]
		]);
	});

	it('merges requests sharing a reference control and keeps the tightest window', () => {
		const shared = (ref: string, days: number, filed: PrereadItem['filed']) => {
			const i = item(ref, 'weak', []);
			i.guidance!.requests = [
				{ id: 'r9', label: 'Minutes', kind: 'record', fresh_days: days, reference_control: 'u' }
			];
			i.filed = filed;
			return i;
		};
		const ev = {
			id: 'e1',
			name: 'Review',
			updated_at: null,
			has_file: true,
			status: null,
			expiry_date: null,
			here: true,
			manual: false
		};
		const rows = requestList([shared('9.3', 400, { r9: [ev] }), shared('5.1', 200, { r9: [ev] })]);
		expect(rows).toHaveLength(1);
		expect(rows[0].items.map((i) => i.ref_id)).toEqual(['9.3', '5.1']);
		expect(rows[0].fresh_days).toBe(200);
		expect(rows[0].filed).toEqual([ev]);
		const twice = shared('6.1.3', 400, { r9: [ev] });
		twice.guidance!.requests.push({ ...twice.guidance!.requests[0], id: 'r10' });
		expect(requestList([twice])[0].items).toHaveLength(1);
		expect(requestList(items).every((r) => r.filed === null)).toBe(true);
	});

	it('keeps session order, drops empty sessions, merges interviewees', () => {
		const plan = sessionPlan(items, [
			{
				id: 'open',
				label: 'Opening',
				members: [],
				requests: [{ id: 'r1', label: 'x', kind: 'document' }]
			},
			{ id: 'none', label: 'Empty', members: ['a.9'] },
			{ id: 'b', label: 'B', members: ['a.2', 'a.1'] }
		]);
		expect(plan.map((s) => s.session.id)).toEqual(['open', 'b']);
		expect(plan[1].reqs.map((r) => r.ref_id)).toEqual(['A.2', 'A.1']);
		expect(plan[1].people).toEqual(['hr', 'ciso']);
	});

	it('groups several requirements of a projected framework under one entry', () => {
		const a = { ...item('4.2 a)', 'gap', []), guide_key: '4.2' };
		const b = { ...item('4.2 b)', 'weak', []), id: 'x', guide_key: '4.2' };
		const plan = sessionPlan([a, b], [{ id: 'ctx', label: 'Context', members: ['4.2'] }]);
		expect(plan[0].reqs.map((r) => r.ref_id)).toEqual(['4.2 a)', '4.2 b)']);
		const rows = requestList([a, b]);
		expect(rows).toHaveLength(1);
		expect(rows[0].items).toHaveLength(2);
	});

	it('shows a hand-paired request as filed even without a reference control', () => {
		const i = item('A.9', 'weak', []);
		i.filed = {
			r1: [
				{
					id: 'e',
					name: 'Export',
					updated_at: null,
					has_file: true,
					status: null,
					expiry_date: null,
					here: true,
					manual: true
				}
			]
		};
		expect(requestList([i])[0].filed).toHaveLength(1);
	});

	it('files requirements with no ISO number under other requirements', () => {
		expect(['4.1', 'a.5.1', 'a.8.34', 'n12'].map((k) => sectionOf(k).key)).toEqual([
			'clauses',
			'a.5',
			'a.8',
			'other'
		]);
	});

	it('escapes tabs in the TSV export', () => {
		const lines = requestListTsv(requestList(items)).split('\n');
		expect(lines).toHaveLength(3);
		expect(lines[1].split('\t')).toHaveLength(8);
	});
});

describe('set-aside requests', () => {
	it('leave the evidence request list', () => {
		const i = item('A.8.25', 'weak', []);
		expect(requestList([i])).toHaveLength(1);
		i.set_aside = { r1: { reason: 'No development' } };
		expect(requestList([i])).toHaveLength(0);
	});
});

describe('rehearsal gate', () => {
	const run = (question: string, persona: Rehearsal['persona'], verdict: Rehearsal['verdict']) =>
		({
			guide: 'g',
			entry: 'a.5.18',
			question,
			persona,
			verdict,
			notes: '',
			mine: true,
			created_at: ''
		}) as Rehearsal;
	const a518 = {
		...item('A.5.18', 'weak', ['iam']),
		guidance: {
			...item('A.5.18', 'weak', ['iam']).guidance!,
			questions: [
				{ id: 'q1', stage: 1 as const, text: 'a' },
				{ id: 'q3', stage: 2 as const, text: 'b' }
			]
		}
	};

	it('passes only when every question has a solid auditor verdict', () => {
		expect(gate([], a518)).toEqual({ solid: 0, total: 2, passed: false });
		// the latest run comes first; a coach run never counts
		const runs = [
			run('q1', 'auditor', 'solid'),
			run('q3', 'coach', ''),
			run('q3', 'auditor', 'shaky')
		];
		expect(gate(runs, a518)).toEqual({ solid: 1, total: 2, passed: false });
		expect(gate([run('q3', 'auditor', 'solid'), ...runs], a518).passed).toBe(true);
	});

	it('queues the questions not yet answered solidly, up to the cap', () => {
		const runs = [run('q1', 'auditor', 'solid'), run('q3', 'auditor', 'shaky')];
		expect(interviewQueue(runs, [a518])).toEqual([
			{ requirement_assessment: a518.id, question: 'q3' }
		]);
		// a second requirement on the same entry adds nothing; an excluded one neither
		const sibling = { ...a518, id: 'other' };
		const excluded = { ...a518, guide_key: 'a.5.15', readiness: 'excluded' as const };
		expect(interviewQueue([], [a518, sibling, excluded])).toHaveLength(2);
		expect(interviewQueue([], [a518], 1)).toHaveLength(1);
	});
});
