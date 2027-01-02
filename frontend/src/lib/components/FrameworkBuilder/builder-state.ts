import { getContext, setContext } from 'svelte';
import { writable, type Writable } from 'svelte/store';
import { apiSaveDraft, BuilderRequestError, type DraftJSON } from './builder-api';
import { m } from '#paraglide/messages.js';
import { safeTranslate } from '#lib/utils/i18n.js';
import { resolveComputeResult, type VisibilityMap } from '#lib/utils/helpers.js';

// --- Types ---

export type Translations = Record<string, Record<string, string>>;

// --- Question widget config ---

export interface SliderConfig {
	widget: 'slider';
	min?: number; // number questions only
	max?: number; // number questions only
	step?: number; // number questions only
}

export function isSliderConfig(
	config: Record<string, unknown> | null | undefined
): config is SliderConfig {
	return !!config && (config as { widget?: unknown }).widget === 'slider';
}

/**
 * Normalize a stored `compute_result` value into one of the four semantic
 * options the builder UI exposes. Delegates to `resolveComputeResult` so the
 * builder, the live edit-page compute, and the backend `resolve_compute_result`
 * all share the same closed set of accepted values (true/false/1/0 legacy
 * literals plus the four semantic strings). Anything else is dropped to null
 * so a typo never silently round-trips back to the database.
 */
function normalizeComputeResult(value: unknown): string | null {
	return resolveComputeResult(value);
}

export interface QuestionChoice {
	id: string;
	urn: string | null;
	ref_id: string | null;
	value: string | null;
	annotation: string | null;
	add_score: number | null;
	compute_result: string | null;
	order: number;
	description: string | null;
	color: string | null;
	select_implementation_groups: string[] | null;
	translations?: Translations | null;
	folder: { id: string; str: string } | string;
	question: string;
}

export interface Question {
	id: string;
	urn: string;
	ref_id: string | null;
	text: string | null;
	annotation: string | null;
	type: 'text' | 'number' | 'boolean' | 'unique_choice' | 'multiple_choice' | 'date';
	config: Record<string, unknown> | null;
	depends_on: Record<string, unknown> | null;
	order: number;
	weight: number;
	/** Quick forms only: an unanswered optional question does not block submission. */
	required?: boolean;
	translations?: Translations | null;
	folder: { id: string; str: string } | string;
	requirement_node: string;
	choices: QuestionChoice[];
}

export interface RequirementNode {
	id: string;
	urn: string | null;
	ref_id: string | null;
	name: string | null;
	description: string | null;
	annotation: string | null;
	parent_urn: string | null;
	order_id: number | null;
	assessable: boolean;
	implementation_groups: string[] | null;
	visibility_expression: string | null;
	/** Quick-form pages only: how question scores combine into the page score. */
	aggregation?: 'sum' | 'max' | 'mean' | null;
	typical_evidence: string | null;
	/** Assessable requirements only: submission is refused while no evidence is attached. */
	evidence_required: boolean;
	weight: number;
	importance: string;
	display_mode: 'default' | 'splash';
	translations?: Translations | null;
	// Links to threats / reference controls: full URNs, as in the library YAML.
	threats: string[];
	reference_controls: string[];
	framework: string | { id: string };
	folder: { id: string; str: string } | string;
}

export interface ScaleLevel {
	ref_id: string;
	label: string;
	description?: string;
	color?: string;
	translations?: Record<string, { label?: string; description?: string }>;
}

export interface Scale {
	ref_id: string;
	label?: string;
	levels: ScaleLevel[];
	translations?: Record<string, { label?: string }>;
}

export interface OutcomeRule {
	ref_id: string;
	annotation: string;
	color: string | null;
	expression: string;
	/** Absent: a yes/no rule, firing when `expression` is true. 'number' computes a value
	 *  instead; 'rating' classifies the answers to its scales into named levels (see
	 *  core.quick_form_ratings); 'staircase' gives the level reached over implementation
	 *  groups (see core.staircase); 'weakest_link' rates nodes by their weakest requirement and
	 *  scores each section (see core.weakest_link).
	 *  A kind reuses another kind's key only with the same meaning and shape; otherwise the
	 *  key is prefixed with the kind (`staircase_levels`, not `levels`). */
	kind?: 'number' | 'rating' | 'staircase' | 'weakest_link';
	label?: string;
	/** Ratings: the scales measured, their named levels, and either a grid (two
	 *  dimensions; rows: the first, low to high) or rules (`when` CEL over `dims`),
	 *  plus, optionally, the page ids that feed it. */
	dimensions?: string[];
	levels?: { ref_id: string; label: string; color?: string; translations?: Translations }[];
	grid?: string[][];
	rules?: { level: string; when: string }[];
	pages?: string[];
	/** Staircases: the implementation groups that are its levels, lowest first; a level per
	 *  top-level section (`per`) or one for the whole audit; whether requirements tagged with
	 *  a lower level count at higher levels too (`cumulative`); the names of level 0 and of
	 *  the sections. */
	staircase_levels?: string[];
	per?: 'depth_1';
	cumulative?: boolean;
	floor_label?: string;
	section_label?: string;
	/** Weakest links: the depth of the nodes rated (1 = top level), and what the results are
	 *  called and weigh. */
	rated_depth?: number;
	result_labels?: Partial<
		Record<
			'compliant' | 'partially_compliant' | 'non_compliant' | 'not_assessed' | 'not_applicable',
			string
		>
	>;
	result_weights?: Partial<Record<'compliant' | 'partially_compliant' | 'non_compliant', number>>;
	/** Frameworks: the rule applies only to audits whose scope includes one of these groups. */
	implementation_groups?: string[];
	translations?: Translations | null;
}

export interface ImplementationGroup {
	ref_id: string;
	name: string;
	description: string;
	default_selected?: boolean;
	target_score?: number;
	translations?: Translations | null;
}

export interface Framework {
	id: string;
	name: string;
	description: string | null;
	annotation: string | null;
	folder: { id: string; str: string };
	library: { id: string; str: string } | null;
	min_score: number;
	max_score: number;
	scores_definition: Record<string, unknown> | null;
	implementation_groups_definition: Record<string, unknown>[] | null;
	outcomes_definition: OutcomeRule[] | null;
	/** Quick forms: the object-reference question naming what a response is about. */
	subject_question_urn?: string | null;
	/** Quick forms: the situation the form is for. */
	use_when?: string | null;
	/** Quick forms: what an accepted response writes, e.g. the vendor's tier. */
	on_accept?: Record<string, unknown>[];
	/** Quick forms: optional wording for the accept/reject buttons and results. */
	decision_labels?: Record<string, string>;
	field_visibility: VisibilityMap;
	/** Audit defaults proposed for new audits of the framework. */
	score_calculation_method?: string;
	anchor_na_to_target?: boolean;
	target_score?: number | null;
	/** Quick forms: ordered levels questions share (`config.scale`). */
	scales_definition?: Scale[];
	locale?: string;
	translations?: Translations | null;
	available_languages?: string[];
	urn: string | null;
	urn_namespace: string;
	ref_id: string | null;
	editing_version: number;
	has_compliance_assessments: boolean;
}

/**
 * A unified tree node for the builder. Replaces the old
 * BuilderSection + BuilderRequirement split — there is no longer a
 * distinction between "sections" and "requirements" at the tree level.
 * A node's role is determined entirely by its `node.assessable`,
 * `node.display_mode`, and whether it has children.
 */
export interface BuilderNode {
	node: RequirementNode;
	questions: BuilderQuestion[];
	children: BuilderNode[];
	depth: number;
}

export interface BuilderQuestion {
	question: Question;
}

// --- URN / ref_id generation utilities ---

/**
 * Slugify a framework name into a URL-safe namespace for URNs.
 * Uses NFKD normalization to strip accents, then ASCII-only filtering.
 * Falls back to first 8 chars of frameworkId for CJK-only names.
 */
export function slugifyFrameworkName(name: string, frameworkId: string): string {
	const normalized = name
		.normalize('NFKD')
		.replace(/[̀-ͯ]/g, '') // strip combining diacritical marks
		.replace(/[^\x00-\x7F]/g, ''); // strip non-ASCII
	let slug = normalized
		.toLowerCase()
		.replace(/[^a-z0-9]+/g, '-')
		.replace(/-{2,}/g, '-')
		.replace(/^-+|-+$/g, '');
	if (slug.length > 60) slug = slug.slice(0, 60).replace(/-+$/, '');
	if (!slug) slug = frameworkId.slice(0, 8);
	return slug;
}

/**
 * Compute a ref_id for a new item based on its siblings and parent.
 * Uses max(existing numeric last segments) + 1 to avoid reusing deleted IDs.
 */
export function computeRefId(
	siblingRefIds: (string | null)[],
	parentRefId: string | null,
	type: 'section' | 'requirement' | 'question' | 'choice'
): string {
	// Only choices and requirements use the separator below; the '-q' form and
	// the old `prefix` were dead (a question returns before the parent branch).
	const separator = type === 'choice' ? '-c' : '.';

	// Extract numeric last segments from sibling ref_ids
	const nums: number[] = [];
	for (const refId of siblingRefIds) {
		if (!refId) continue;
		let lastPart: string;
		if (type === 'question') {
			// Count the new default ("3"), legacy "q3" / "<parent>-q3", and a
			// collision-suffixed id ("3-2" counts as 3); a named question is
			// skipped even when it ends in digits ("iso-27001").
			const match = refId.match(/(?:^q?|-q)(\d+)(?:-\d+)?$/);
			if (match) nums.push(parseInt(match[1], 10));
			continue;
		} else if (type === 'choice') {
			const match = refId.match(/-c(\d+)(?:-\d+)?$/);
			if (match) nums.push(parseInt(match[1], 10));
			continue;
		} else {
			// section or requirement: take the last dot-segment
			const parts = refId.split('.');
			lastPart = parts[parts.length - 1];
		}
		const n = parseInt(lastPart, 10);
		if (!isNaN(n)) nums.push(n);
	}

	// A numbered sibling sets the next number. Otherwise sections and
	// requirements fall back to a positional count, but questions and choices
	// start at 1 so a set of only named questions doesn't skip the first to 2.
	const countsFromName = type === 'section' || type === 'requirement';
	const next =
		nums.length > 0
			? Math.max(...nums) + 1
			: countsFromName && siblingRefIds.length > 0
				? siblingRefIds.length + 1
				: 1;

	if (type === 'section') return String(next);
	// Like the Excel converter: a question is numbered under its requirement.
	if (type === 'question') return String(next);
	if (parentRefId) return `${parentRefId}${separator}${next}`;
	// Fallback when parent has no ref_id
	if (type === 'choice') return `c${next}`;
	return `${next}`;
}

/**
 * Generate a URN for a framework item.
 */
export function generateUrn(
	type: 'req_node' | 'qf_page' | 'question' | 'question_choice',
	slug: string,
	refId: string,
	urnNamespace: string = 'custom'
): string {
	return `urn:${urnNamespace}:risk:${type}:${slug}:${refId}`;
}

/**
 * Extract the node_id (mobile part) from a URN — everything after the 5th
 * colon. Mirrors the backend `extract_node_id`. node_id is the framework's
 * internal stable identifier; it must be unique per type within a framework
 * because CEL context and `parent_urn`/`depends_on` references key on it.
 */
export function extractNodeId(urn: string | null | undefined): string | null {
	if (!urn) return null;
	const parts = urn.split(':');
	if (parts.length <= 5) return null;
	const id = parts.slice(5).join(':').trim();
	return id || null;
}

/** Replace the node_id segment of a URN, preserving namespace, type and slug. */
function withNodeId(urn: string, nodeId: string): string {
	const parts = urn.split(':');
	if (parts.length <= 5) return urn;
	return [...parts.slice(0, 5), nodeId].join(':');
}

const REWRITABLE_URN_TYPES = new Set(['req_node', 'question', 'question_choice']);

/**
 * Rewrite segment 1 (namespace) and segment 4 (slug) of a rewritable child URN,
 * preserving the node_id (segments 5+). Mirrors the backend `rewrite_child_urns`
 * so the client and server agree on a framework's URNs after a rename.
 */
function rewriteUrnNsSlug(urn: string | null, newNs: string, newSlug: string): string | null {
	if (!urn) return urn;
	const parts = urn.split(':');
	if (
		parts.length >= 6 &&
		parts[0] === 'urn' &&
		parts[2] === 'risk' &&
		REWRITABLE_URN_TYPES.has(parts[3])
	) {
		parts[1] = newNs;
		parts[4] = newSlug;
		return parts.join(':');
	}
	return urn;
}

function rewriteDependsOnUrns(
	dependsOn: Record<string, unknown> | null | undefined,
	newNs: string,
	newSlug: string
): Record<string, unknown> | null | undefined {
	if (!dependsOn || typeof dependsOn !== 'object') return dependsOn;
	const result: Record<string, unknown> = { ...dependsOn };
	if (typeof result.question === 'string') {
		result.question = rewriteUrnNsSlug(result.question, newNs, newSlug);
	}
	if (Array.isArray(result.answers)) {
		result.answers = result.answers.map((a) =>
			typeof a === 'string' ? rewriteUrnNsSlug(a, newNs, newSlug) : a
		);
	}
	return result;
}

/**
 * Rewrite every stored child URN in the builder tree to a new namespace/slug,
 * preserving node_ids. Returns a new tree so Svelte stores react. Covers node
 * urn + parent_urn, question urn + depends_on, and choice urn.
 */
function rewriteTreeUrns(nodes: BuilderNode[], newNs: string, newSlug: string): BuilderNode[] {
	return nodes.map((bn) => ({
		...bn,
		node: {
			...bn.node,
			urn: rewriteUrnNsSlug(bn.node.urn, newNs, newSlug),
			parent_urn: rewriteUrnNsSlug(bn.node.parent_urn, newNs, newSlug)
		},
		questions: bn.questions.map((bq) => ({
			...bq,
			question: {
				...bq.question,
				urn: rewriteUrnNsSlug(bq.question.urn, newNs, newSlug) ?? bq.question.urn,
				depends_on: rewriteDependsOnUrns(bq.question.depends_on, newNs, newSlug),
				choices: bq.question.choices.map((c) => ({
					...c,
					urn: rewriteUrnNsSlug(c.urn, newNs, newSlug)
				}))
			}
		})),
		children: rewriteTreeUrns(bn.children, newNs, newSlug)
	}));
}

/**
 * Rewrite page/question/choice node ids a rule names, after a save renamed
 * them (see the urn map). Only reference positions are touched: `pages[...]`,
 * `answers[...]` and a choice id before `in answers[`. Mirrors
 * `rebase_expression` on the server, which already applied it to what it stored.
 */
export function rebaseExpression(
	expression: string | null | undefined,
	urnMap: Record<string, string>
): string | null | undefined {
	if (!expression) return expression;
	const pages = new Map<string, string>();
	const questions = new Map<string, string>();
	const choices = new Map<string, string>();
	for (const [oldUrn, newUrn] of Object.entries(urnMap)) {
		if (!oldUrn.includes(':')) continue;
		const from = extractNodeId(oldUrn);
		const to = extractNodeId(newUrn);
		if (!from || !to || from === to) continue;
		(newUrn.includes(':choice:') ? choices : newUrn.includes(':question:') ? questions : pages).set(
			from,
			to
		);
	}
	if (!pages.size && !questions.size && !choices.size) return expression;
	return (
		expression
			// `pages` (quick forms) and `requirements` (frameworks) both name nodes.
			.replace(
				/\b(pages|requirements|answers)\[\s*(["'])(.*?)\2\s*\]/g,
				(match, scope, quote, id) => {
					const to = (scope === 'answers' ? questions : pages).get(id);
					return to ? `${scope}[${quote}${to}${quote}]` : match;
				}
			)
			.replace(/(["'])([^"'\\]*)\1(\s+in\s+answers\s*\[)/g, (match, quote, id, rest) => {
				const to = choices.get(id);
				return to ? `${quote}${to}${quote}${rest}` : match;
			})
	);
}

/** A rule ID as CEL reads it (`values.<id>`): letters, digits and _, not starting with a digit. */
export const RULE_ID = /^[A-Za-z_][A-Za-z0-9_]*$/;

/** What is wrong with a rule's ID, as the server's code, or null. */
export function ruleIdProblem(ref: string, others: string[]): string | null {
	if (!ref.trim()) return 'outcomeRuleIdRequired';
	if (!RULE_ID.test(ref)) return 'outcomeRuleIdInvalid';
	if (others.includes(ref)) return 'outcomeRuleIdDuplicate';
	return null;
}

/** A rule ID from its label, e.g. "Inherent risk" → inherent_risk, free among `taken`. */
export function ruleIdFromLabel(label: string, taken: string[]): string {
	const base =
		label
			.normalize('NFKD')
			.replace(/[\u0300-\u036f]/g, '')
			.toLowerCase()
			.replace(/[^a-z0-9]+/g, '_')
			.replace(/^_+|_+$/g, '') || 'rule';
	const name = /^[0-9]/.test(base) ? `rule_${base}` : base;
	if (!taken.includes(name)) return name;
	let n = 2;
	while (taken.includes(`${name}_${n}`)) n++;
	return `${name}_${n}`;
}

/** A refused save as the author should read it: what failed, then where. */
export function describeSaveError(error: unknown): string {
	const message = error instanceof Error ? error.message : String(error);
	const details = error instanceof BuilderRequestError ? error.details : [];
	const where = (detail: Record<string, unknown>) => {
		const ref = String(detail.ref_id ?? '');
		if (detail.where === 'subject_question') return m.builderSubjectQuestion();
		if (detail.where === 'page_visibility') return m.builderErrorPage({ ref });
		if (detail.where === 'requirement_visibility') return m.builderErrorRequirement({ ref });
		if (detail.where === 'outcome') return m.builderErrorRule({ ref });
		if (detail.where === 'on_accept') return m.onAcceptSection();
		return ref;
	};
	const lines = details.map((detail) =>
		detail && typeof detail === 'object'
			? `${where(detail as Record<string, unknown>)}: ${safeTranslate(String((detail as Record<string, unknown>).error ?? ''))}`
			: String(detail)
	);
	return [safeTranslate(message), ...lines].join('\n');
}

/**
 * Adopt the URNs the server settled on at save. Keys are the editor's URNs or
 * ids (lowercased), values the canonical URNs. Ids are untouched, so open
 * panels and selections survive; without this every later save re-mints new
 * content and references to it (subject, depends_on) point at nothing.
 */
export function applyUrnMap(nodes: BuilderNode[], urnMap: Record<string, string>): BuilderNode[] {
	const map = (value: string | null | undefined, id?: string): string | null => {
		const byUrn = value ? urnMap[value.toLowerCase()] : undefined;
		const byId = id ? urnMap[id.toLowerCase()] : undefined;
		return byUrn ?? (value ? value : (byId ?? null));
	};
	const mapDependsOn = (dependsOn: Record<string, unknown> | null) => {
		if (!dependsOn || typeof dependsOn !== 'object') return dependsOn;
		const result: Record<string, unknown> = { ...dependsOn };
		if (typeof result.question === 'string') result.question = map(result.question);
		if (Array.isArray(result.answers)) {
			result.answers = result.answers.map((a) => (typeof a === 'string' ? map(a) : a));
		}
		return result;
	};
	return nodes.map((bn) => ({
		...bn,
		node: {
			...bn.node,
			urn: map(bn.node.urn, bn.node.id),
			parent_urn: map(bn.node.parent_urn)
		},
		questions: bn.questions.map((bq) => ({
			...bq,
			question: {
				...bq.question,
				urn: map(bq.question.urn, bq.question.id) ?? bq.question.urn,
				depends_on: mapDependsOn(bq.question.depends_on),
				choices: bq.question.choices.map((c) => ({ ...c, urn: map(c.urn, c.id) }))
			}
		})),
		children: applyUrnMap(bn.children, urnMap)
	}));
}

/** Node conditions rebased on a save's URN map, through the whole tree. */
export function rebaseNodeConditions(
	nodes: BuilderNode[],
	urnMap: Record<string, string>
): BuilderNode[] {
	return nodes.map((bn) => ({
		...bn,
		node: {
			...bn.node,
			visibility_expression: rebaseExpression(bn.node.visibility_expression, urnMap) ?? null
		},
		children: rebaseNodeConditions(bn.children, urnMap)
	}));
}

/**
 * Return a node_id not present in `taken`, appending `-2`, `-3`, … to the
 * candidate until free. Used so a new item's URN never reuses the frozen
 * node_id of an item that was renamed or moved.
 */
function uniqueNodeId(candidate: string, taken: Set<string>): string {
	if (!taken.has(candidate)) return candidate;
	let n = 2;
	while (taken.has(`${candidate}-${n}`)) n++;
	return `${candidate}-${n}`;
}

/** Collect the node_ids currently used by items of a given URN type. */
function collectNodeIds(
	roots: BuilderNode[],
	type: 'req_node' | 'question' | 'question_choice'
): Set<string> {
	const ids = new Set<string>();
	const walk = (list: BuilderNode[]) => {
		for (const bn of list) {
			if (type === 'req_node') {
				const id = extractNodeId(bn.node.urn);
				if (id) ids.add(id);
			} else {
				for (const bq of bn.questions) {
					if (type === 'question') {
						const id = extractNodeId(bq.question.urn);
						if (id) ids.add(id);
					} else {
						for (const c of bq.question.choices) {
							const id = extractNodeId(c.urn);
							if (id) ids.add(id);
						}
					}
				}
			}
			walk(bn.children);
		}
	};
	walk(roots);
	return ids;
}

/**
 * Repair requirement nodes that share a node_id (and therefore a full URN) —
 * a corruption older drafts can carry because node_ids were frozen at creation
 * while ref_ids could be renamed and new nodes could regenerate a freed id.
 *
 * Runs on the flat node list before the tree is built: the first occurrence
 * keeps its node_id, later collisions get a fresh unique one. `parent_urn`
 * references are intentionally left pointing at the shared URN, so any
 * ambiguous children stay attached to the first occurrence and the renamed
 * duplicate becomes a standalone node the user can re-place — duplicate URNs
 * make a precise parent reattachment impossible. Returns true if anything was
 * changed. Mutates the nodes in place.
 */
function repairDuplicateNodeIds(nodes: RequirementNode[]): boolean {
	// `used` is pre-seeded with every node_id in the draft so a replacement
	// can never collide with a later legitimate owner of that id.
	const used = new Set<string>();
	for (const n of nodes) {
		const nid = extractNodeId(n.urn);
		if (nid) used.add(nid);
	}
	const seen = new Set<string>();
	let changed = false;
	for (const n of nodes) {
		const nid = extractNodeId(n.urn);
		if (!nid || !n.urn) continue;
		if (!seen.has(nid)) {
			seen.add(nid);
			continue;
		}
		// Duplicate. Prefer a node_id derived from the node's own ref_id: in
		// the common corruption (URN drifted onto a sibling's while the ref_id
		// stayed intact) this restores the node's ORIGINAL URN — which also
		// matches the DB row, so the publish-time URN lock for frameworks
		// with audits doesn't reject the repaired draft as a rename. Only
		// URN-safe ref_ids qualify; ref_id is otherwise free text.
		const refId = n.ref_id?.trim() ?? '';
		const base = /^[A-Za-z0-9._-]+$/.test(refId) ? refId : nid;
		const newNid = uniqueNodeId(base, used);
		used.add(newNid);
		n.urn = withNodeId(n.urn, newNid);
		changed = true;
	}
	return changed;
}

/**
 * Self-heal duplicate question / question_choice node_ids in a hydrated draft,
 * mutating URNs in place. node_id must be unique per type (publish-time rewrite
 * collapses divergent-slug duplicates onto one URN otherwise). The sibling of
 * `repairDuplicateNodeIds`, which only covers requirement nodes.
 */
function repairDuplicateChildNodeIds(questions: Question[]): boolean {
	let changed = false;

	const dedupe = (items: { urn: string | null; ref_id: string | null }[]): void => {
		const used = new Set<string>();
		for (const it of items) {
			const nid = extractNodeId(it.urn);
			if (nid) used.add(nid);
		}
		const seen = new Set<string>();
		for (const it of items) {
			const nid = extractNodeId(it.urn);
			if (!nid || !it.urn) continue;
			if (!seen.has(nid)) {
				seen.add(nid);
				continue;
			}
			const refId = it.ref_id?.trim() ?? '';
			const base = /^[A-Za-z0-9._-]+$/.test(refId) ? refId : nid;
			const newNid = uniqueNodeId(base, used);
			used.add(newNid);
			it.urn = withNodeId(it.urn, newNid);
			changed = true;
		}
	};

	dedupe(questions);
	dedupe(questions.flatMap((q) => q.choices));
	return changed;
}

// --- Recursive helpers ---

/** Recursively map over a requirement tree, applying fn to each requirement */
function mapRequirements(
	reqs: BuilderNode[],
	fn: (req: BuilderNode) => BuilderNode
): BuilderNode[] {
	return reqs.map((req) => {
		const updated = fn(req);
		return { ...updated, children: mapRequirements(updated.children, fn) };
	});
}

/** Find a requirement by node ID in a recursive tree */
function findRequirement(reqs: BuilderNode[], nodeId: string): BuilderNode | null {
	for (const req of reqs) {
		if (req.node.id === nodeId) return req;
		const found = findRequirement(req.children, nodeId);
		if (found) return found;
	}
	return null;
}

/** Remove a requirement by node ID from a recursive tree */
function removeRequirement(reqs: BuilderNode[], nodeId: string): BuilderNode[] {
	return reqs
		.filter((req) => req.node.id !== nodeId)
		.map((req) => ({ ...req, children: removeRequirement(req.children, nodeId) }));
}

/** Add a child requirement under a parent node ID */
function addChildToRequirement(
	reqs: BuilderNode[],
	parentNodeId: string,
	child: BuilderNode
): BuilderNode[] {
	return reqs.map((req) => {
		if (req.node.id === parentNodeId) {
			return { ...req, children: [...req.children, child] };
		}
		return { ...req, children: addChildToRequirement(req.children, parentNodeId, child) };
	});
}

/** Apply a function to a specific requirement found by node ID */
function updateRequirementById(
	reqs: BuilderNode[],
	nodeId: string,
	fn: (req: BuilderNode) => BuilderNode
): BuilderNode[] {
	return reqs.map((req) => {
		if (req.node.id === nodeId) return fn(req);
		return { ...req, children: updateRequirementById(req.children, nodeId, fn) };
	});
}

// --- Serialization / Hydration helpers ---

/** Extract a plain folder_id string from a folder that may be an object or string */
export function extractFolderId(folder: { id: string; str: string } | string): string {
	return typeof folder === 'string' ? folder : folder.id;
}

/** Extract a plain requirement_node ID string */
export function extractRequirementNodeId(rn: string | { id: string }): string {
	return typeof rn === 'string' ? rn : rn.id;
}

/** Get a translated field value */
export function getTranslation(
	translations: Translations | null | undefined,
	lang: string,
	field: string
): string {
	return translations?.[lang]?.[field] ?? '';
}

/** Return a new translations dict with one field updated */
export function withTranslation(
	translations: Translations | null | undefined,
	lang: string,
	field: string,
	value: string
): Translations {
	const current = translations ?? {};
	const langDict = { ...current[lang], [field]: value };
	if (!value) delete langDict[field];
	return { ...current, [lang]: langDict };
}

/**
 * Whether a requirement passes an implementation-group filter.
 * Mirrors audit semantics (ComplianceAssessment.get_requirement_assessments):
 * with a selection active, a requirement is kept only if its own IGs
 * intersect the selection — requirements with no IGs are excluded.
 */
export function nodePassesIgFilter(
	implementationGroups: string[] | null | undefined,
	selected: ReadonlySet<string>
): boolean {
	if (selected.size === 0) return true;
	return (implementationGroups ?? []).some((g) => selected.has(g));
}

/** Serialize a single RequirementNode into its flat persistence shape. */
export function serializeNode(n: RequirementNode): Record<string, unknown> {
	return {
		id: n.id,
		urn: n.urn,
		ref_id: n.ref_id,
		name: n.name,
		description: n.description,
		annotation: n.annotation,
		parent_urn: n.parent_urn,
		order_id: n.order_id,
		assessable: n.assessable,
		implementation_groups: n.implementation_groups,
		visibility_expression: n.visibility_expression,
		aggregation: n.aggregation ?? null,
		typical_evidence: n.typical_evidence,
		evidence_required: n.evidence_required,
		weight: n.weight,
		importance: n.importance,
		display_mode: n.display_mode,
		threats: n.threats ?? [],
		reference_controls: n.reference_controls ?? [],
		folder_id: extractFolderId(n.folder),
		translations: n.translations ?? null
	};
}

/**
 * Serialize the current builder state into a flat DraftJSON for persistence.
 */
export function serializeDraft(fw: Framework, rootNodes: BuilderNode[]): DraftJSON {
	const nodes: Record<string, unknown>[] = [];
	const questions: Record<string, unknown>[] = [];
	const choices: Record<string, unknown>[] = [];
	let globalOrder = 0;

	function pushNode(n: RequirementNode) {
		const serialized = serializeNode(n);
		serialized.order_id = globalOrder++;
		nodes.push(serialized);
	}

	function walk(tree: BuilderNode[]) {
		for (const bn of tree) {
			pushNode(bn.node);
			for (const bq of bn.questions) {
				const q = bq.question;
				questions.push({
					id: q.id,
					urn: q.urn,
					ref_id: q.ref_id,
					text: q.text,
					annotation: q.annotation,
					type: q.type,
					config: q.config,
					depends_on: q.depends_on,
					order: q.order,
					weight: q.weight,
					required: q.required ?? true,
					requirement_node_id: extractRequirementNodeId(q.requirement_node),
					folder_id: extractFolderId(q.folder),
					translations: q.translations ?? null
				});
				for (const c of q.choices) {
					choices.push({
						id: c.id,
						urn: c.urn,
						ref_id: c.ref_id,
						value: c.value,
						annotation: c.annotation,
						add_score: c.add_score,
						compute_result: normalizeComputeResult(c.compute_result),
						order: c.order,
						description: c.description,
						color: c.color,
						select_implementation_groups: c.select_implementation_groups,
						question_id: c.question,
						folder_id: extractFolderId(c.folder),
						translations: c.translations ?? null
					});
				}
			}
			walk(bn.children);
		}
	}

	walk(rootNodes);

	return {
		// Bumped when the draft shape changes incompatibly; the backend
		// rejects drafts from a newer schema instead of crashing on them.
		schema_version: 1,
		framework_meta: {
			name: fw.name,
			description: fw.description,
			annotation: fw.annotation,
			locale: fw.locale,
			translations: fw.translations ?? {},
			available_languages: fw.available_languages ?? [],
			min_score: fw.min_score,
			max_score: fw.max_score,
			scores_definition: fw.scores_definition,
			implementation_groups_definition: fw.implementation_groups_definition,
			outcomes_definition: fw.outcomes_definition as Record<string, unknown>[] | null,
			subject_question_urn: fw.subject_question_urn ?? null,
			on_accept: fw.on_accept ?? [],
			decision_labels: fw.decision_labels ?? {},
			use_when: fw.use_when ?? null,
			scales_definition: (fw.scales_definition ?? []) as unknown as Record<string, unknown>[],
			field_visibility: fw.field_visibility,
			score_calculation_method: fw.score_calculation_method,
			anchor_na_to_target: fw.anchor_na_to_target,
			target_score: fw.target_score,
			urn_namespace: fw.urn_namespace,
			ref_id: fw.ref_id
		},
		nodes,
		questions,
		choices
	};
}

/**
 * Hydrate draft JSON (flat arrays with _id suffixed FK fields) into
 * the RequirementNode[] and Question[] format expected by buildTree.
 */
export function hydrateDraft(
	draft: DraftJSON,
	frameworkId: string
): {
	frameworkPatch: Partial<Framework>;
	nodes: RequirementNode[];
	questions: Question[];
} {
	const meta = draft.framework_meta;
	const frameworkPatch: Partial<Framework> = {
		name: meta.name,
		description: meta.description,
		annotation: meta.annotation ?? null,
		locale: meta.locale ?? 'en',
		translations: meta.translations ?? {},
		available_languages: meta.available_languages ?? [],
		min_score: meta.min_score,
		max_score: meta.max_score,
		scores_definition: meta.scores_definition,
		implementation_groups_definition: meta.implementation_groups_definition,
		outcomes_definition: meta.outcomes_definition as OutcomeRule[] | null,
		subject_question_urn: (meta.subject_question_urn ?? null) as string | null,
		on_accept: (meta.on_accept ?? []) as Record<string, unknown>[],
		...(meta.decision_labels !== undefined ? { decision_labels: meta.decision_labels } : {}),
		use_when: meta.use_when ?? null,
		scales_definition: (meta.scales_definition ?? []) as unknown as Scale[],
		field_visibility: meta.field_visibility ?? {},
		score_calculation_method: meta.score_calculation_method,
		anchor_na_to_target: meta.anchor_na_to_target,
		target_score: meta.target_score,
		urn_namespace: meta.urn_namespace ?? 'custom',
		ref_id: meta.ref_id ?? null
	};

	// Build a lookup from question_id to choices
	const choicesByQuestion = new Map<string, QuestionChoice[]>();
	for (const c of draft.choices) {
		const qId = (c.question_id ?? c.question) as string;
		if (!choicesByQuestion.has(qId)) choicesByQuestion.set(qId, []);
		choicesByQuestion.get(qId)!.push({
			id: c.id as string,
			urn: (c.urn ?? null) as string | null,
			ref_id: (c.ref_id ?? null) as string | null,
			value: (c.value ?? null) as string | null,
			annotation: (c.annotation ?? null) as string | null,
			add_score: (c.add_score ?? null) as number | null,
			compute_result: normalizeComputeResult(c.compute_result),
			order: (c.order ?? 0) as number,
			description: (c.description ?? null) as string | null,
			color: (c.color ?? null) as string | null,
			select_implementation_groups: (c.select_implementation_groups ?? null) as string[] | null,
			translations: (c.translations ?? null) as Translations | null,
			folder: (c.folder_id ?? c.folder ?? '') as string,
			question: qId
		});
	}

	const questions: Question[] = draft.questions.map((q) => {
		const nodeId = (q.requirement_node_id ?? q.requirement_node) as string;
		const qId = q.id as string;
		return {
			id: qId,
			urn: (q.urn ?? '') as string,
			ref_id: (q.ref_id ?? null) as string | null,
			text: (q.text ?? null) as string | null,
			annotation: (q.annotation ?? null) as string | null,
			type: (q.type ?? 'text') as Question['type'],
			config: (q.config ?? null) as Record<string, unknown> | null,
			depends_on: (q.depends_on ?? null) as Record<string, unknown> | null,
			order: (q.order ?? 0) as number,
			weight: (q.weight ?? 1) as number,
			required: (q.required ?? true) as boolean,
			translations: (q.translations ?? null) as Translations | null,
			folder: (q.folder_id ?? q.folder ?? '') as string,
			requirement_node: nodeId,
			choices: (choicesByQuestion.get(qId) ?? []).sort((a, b) => a.order - b.order)
		};
	});

	const nodes: RequirementNode[] = draft.nodes.map((n) => ({
		id: n.id as string,
		urn: (n.urn ?? null) as string | null,
		ref_id: (n.ref_id ?? null) as string | null,
		name: (n.name ?? null) as string | null,
		description: (n.description ?? null) as string | null,
		annotation: (n.annotation ?? null) as string | null,
		parent_urn: (n.parent_urn ?? null) as string | null,
		order_id: (n.order_id ?? null) as number | null,
		assessable: (n.assessable ?? false) as boolean,
		implementation_groups: (n.implementation_groups ?? null) as string[] | null,
		visibility_expression: (n.visibility_expression ?? null) as string | null,
		aggregation: (n.aggregation ?? null) as RequirementNode['aggregation'],
		typical_evidence: (n.typical_evidence ?? null) as string | null,
		evidence_required: (n.evidence_required ?? false) as boolean,
		weight: (n.weight ?? 1) as number,
		importance: (n.importance ?? '') as string,
		display_mode: (n.display_mode ?? 'default') as 'default' | 'splash',
		translations: (n.translations ?? null) as Translations | null,
		threats: (n.threats ?? []) as string[],
		reference_controls: (n.reference_controls ?? []) as string[],
		framework: (n.framework ?? frameworkId) as string,
		folder: (n.folder_id ?? n.folder ?? '') as string
	}));

	return { frameworkPatch, nodes, questions };
}

// --- Pre-publish validation (exported for testing) ---

export interface ValidationError {
	key: string;
	message: string;
}

/**
 * Validate framework and nodes before publishing.
 * Returns an array of validation errors (empty if valid).
 */
export function validateDraft(fw: Framework, rootNodes: BuilderNode[]): ValidationError[] {
	const errors: ValidationError[] = [];

	if (!fw.name || fw.name.trim().length === 0) {
		errors.push({ key: 'publish', message: m.builderFrameworkNameRequired() });
	} else if (fw.name.length > 200) {
		errors.push({
			key: 'publish',
			message: m.builderFrameworkNameTooLong({ length: fw.name.length })
		});
	}

	function validate(tree: BuilderNode[]) {
		for (const bn of tree) {
			const n = bn.node;
			const label = n.ref_id ?? `#${n.order_id ?? '?'}`;
			if (n.name && n.name.length > 200) {
				errors.push({
					key: `node-${n.id}`,
					message: m.builderNodeNameTooLong({ length: n.name.length })
				});
			}
			if (n.ref_id && n.ref_id.length > 100) {
				errors.push({
					key: `node-${n.id}`,
					message: m.builderRefIdTooLong({ label, length: n.ref_id.length })
				});
			}
			if (n.urn && n.urn.length > 255) {
				errors.push({
					key: `node-${n.id}`,
					message: m.builderUrnTooLong({ label, length: n.urn.length })
				});
			}

			for (const bq of bn.questions) {
				const q = bq.question;
				if (isSliderConfig(q.config)) {
					const qLabel = q.ref_id ?? q.urn ?? q.id;
					if (q.type === 'number') {
						const { min, max, step } = q.config;
						if (typeof min !== 'number' || typeof max !== 'number' || min >= max) {
							errors.push({
								key: `question-${q.id}`,
								message: `'${qLabel}': ${m.sliderMinMustBeLessThanMax()}`
							});
						} else if (typeof step !== 'number' || step <= 0) {
							errors.push({
								key: `question-${q.id}`,
								message: `'${qLabel}': ${m.sliderStepMustBeGreaterThanZero()}`
							});
						} else if (step > max - min) {
							errors.push({
								key: `question-${q.id}`,
								message: `'${qLabel}': ${m.sliderStepCannotExceedRange()}`
							});
						}
					} else if (q.type === 'unique_choice') {
						if (q.choices.length < 2) {
							errors.push({
								key: `question-${q.id}`,
								message: `'${qLabel}': ${m.sliderNeedsAtLeastTwoChoices()}`
							});
						}
					}
				}
			}

			validate(bn.children);
		}
	}

	validate(rootNodes);
	return errors;
}

// --- Tree builder ---

export function buildTree(nodes: RequirementNode[], questions: Question[]): BuilderNode[] {
	const questionsByNode = new Map<string, Question[]>();
	for (const q of questions) {
		const nodeId = typeof q.requirement_node === 'string' ? q.requirement_node : q.requirement_node;
		if (!questionsByNode.has(nodeId)) questionsByNode.set(nodeId, []);
		questionsByNode.get(nodeId)!.push(q);
	}

	const childrenByUrn = new Map<string, RequirementNode[]>();
	for (const node of nodes) {
		if (node.parent_urn) {
			if (!childrenByUrn.has(node.parent_urn)) childrenByUrn.set(node.parent_urn, []);
			childrenByUrn.get(node.parent_urn)!.push(node);
		}
	}
	for (const children of childrenByUrn.values()) {
		children.sort((a, b) => (a.order_id ?? 0) - (b.order_id ?? 0));
	}

	function build(parentUrn: string | null, depth: number): BuilderNode[] {
		const raw = parentUrn
			? (childrenByUrn.get(parentUrn) ?? [])
			: nodes.filter((n) => !n.parent_urn).sort((a, b) => (a.order_id ?? 0) - (b.order_id ?? 0));
		return raw.map((n) => ({
			node: n,
			questions: (questionsByNode.get(n.id) ?? [])
				.sort((a, b) => a.order - b.order)
				.map((q) => ({ question: q })),
			children: n.urn ? build(n.urn, depth + 1) : [],
			depth
		}));
	}

	return build(null, 0);
}

// --- State ---

const CONTEXT_KEY = 'framework-builder';

export type NodePreset = 'blank' | 'group' | 'requirement' | 'splash';

/** What the editor is authoring: a framework tree, or a quick form whose
 * nodes are flat pages (always assessable, no scoring or grouping vocabulary). */
export type BuilderMode = 'framework' | 'quick_form';

export interface BuilderStore {
	/** Target of the _action protocol calls (framework id or adapter path) */
	apiTarget: string;
	mode: BuilderMode;
	framework: Writable<Framework>;
	rootNodes: Writable<BuilderNode[]>;
	saving: Writable<boolean>;
	errors: Writable<Map<string, string>>;
	activeSection: Writable<string>;
	hasPendingFlush: Writable<boolean>;
	unsaved: Writable<boolean>;
	unpublished: Writable<boolean>;
	isScrolling: Writable<boolean>;
	clearError: (key: string) => void;

	addNode: (opts: { parent: string | null; preset?: NodePreset; afterIndex?: number }) => void;
	deleteNode: (nodeId: string) => void;
	reorderNodes: (parentNodeId: string | null, fromIndex: number, toIndex: number) => void;
	indentNode: (nodeId: string) => boolean;
	outdentNode: (nodeId: string) => boolean;
	toggleAssessable: (nodeId: string) => void;
	setDisplayMode: (nodeId: string, mode: 'default' | 'splash') => void;

	updateNode: (nodeId: string, patch: Record<string, unknown>) => void;
	addQuestion: (reqNodeId: string, type?: Question['type']) => Question | undefined;
	updateQuestion: (questionId: string, patch: Record<string, unknown>) => void;
	deleteQuestion: (reqNodeId: string, qIndex: number) => void;
	addChoice: (reqNodeId: string, qIndex: number) => void;
	updateChoice: (choiceId: string, patch: Record<string, unknown>) => void;
	deleteChoice: (reqNodeId: string, qIndex: number, choiceIndex: number) => void;
	reorderQuestions: (reqNodeId: string, fromIndex: number, toIndex: number) => void;
	reorderChoices: (reqNodeId: string, qIndex: number, fromIndex: number, toIndex: number) => void;
	updateFramework: (patch: Record<string, unknown>) => void;
	activeLanguage: Writable<string | null>;
	setActiveLanguage: (lang: string | null) => void;
	getTranslationProgress: (lang: string) => { translated: number; total: number };
	copyFromBase: (lang: string) => void;
	addLanguage: (lang: string) => void;
	removeLanguage: (lang: string) => void;
	setBaseLocale: (locale: string) => void;
	flushDraft: () => Promise<boolean>;
	destroy: () => void;
}

/**
 * Create the builder state. Accepts either:
 * 1. Draft JSON (from editing_draft) -- hydrates from flat arrays
 * 2. Relational data (frameworkData, nodes, questions) -- builds tree directly
 */
export function createBuilderState(
	frameworkData: Framework,
	nodes: RequirementNode[],
	questions: Question[],
	editingDraft?: DraftJSON | null,
	options?: { apiTarget?: string; mode?: BuilderMode }
): BuilderStore {
	const mode: BuilderMode = options?.mode ?? 'framework';
	const folderId =
		typeof frameworkData.folder === 'string' ? frameworkData.folder : frameworkData.folder.id;
	const frameworkId = frameworkData.id;
	// Where the _action protocol calls go. Defaults to the live-framework
	// builder proxy; the library builder passes its own adapter path.
	const apiTarget = options?.apiTarget ?? frameworkId;
	function getUrnNs(): string {
		return get(framework).urn_namespace || 'custom';
	}

	// If we have a draft, hydrate from it; otherwise use relational data
	let initialNodes = nodes;
	let initialQuestions = questions;
	let initialFrameworkData = frameworkData;

	if (editingDraft) {
		const hydrated = hydrateDraft(editingDraft, frameworkId);
		initialNodes = hydrated.nodes;
		initialQuestions = hydrated.questions;
		initialFrameworkData = { ...frameworkData, ...hydrated.frameworkPatch } as Framework;
	}

	// Reactive slug: prefer the user-typed ref_id (mid-session rename), fall
	// back to slugify(name) for legacy frameworks where ref_id is null.
	function getFwSlug(): string {
		const fw = get(framework);
		const refId = fw.ref_id;
		if (refId && refId.length > 0) return refId;
		return slugifyFrameworkName(fw.name, frameworkId);
	}

	const framework = writable<Framework>(initialFrameworkData);
	// Self-heal drafts that carry duplicate node_ids (a corruption from older
	// builder versions that froze node_ids at creation). Only drafts are
	// repaired — live relational data is validated at publish time and the
	// repair would otherwise try to rewrite published URNs. Runs on the flat
	// list before buildTree (which keys children by parent_urn and would
	// otherwise duplicate subtrees under colliding URNs). Marked
	// unsaved/unpublished so it persists on the next save or publish.
	// Run both repairs (array avoids `||` short-circuiting the second).
	const didRepairNodeIds = editingDraft
		? [repairDuplicateNodeIds(initialNodes), repairDuplicateChildNodeIds(initialQuestions)].some(
				Boolean
			)
		: false;
	const initialRootNodes = buildTree(initialNodes, initialQuestions);
	const rootNodes = writable<BuilderNode[]>(initialRootNodes);
	const saving = writable(false);
	const errors = writable<Map<string, string>>(new Map());
	const activeSection = writable<string>(initialRootNodes[0]?.node.id ?? '');
	const hasPendingFlush = writable(false);
	// A node_id repair produces local edits not yet saved to the draft.
	const unsaved = writable(didRepairNodeIds); // local edits not yet saved to draft
	// Check if the draft was marked dirty by a prior save-draft call
	const draftMarkedDirty = editingDraft && (editingDraft as any)._dirty === true;
	const unpublished = writable(!!draftMarkedDirty || didRepairNodeIds);
	const isScrolling = writable(false);
	const activeLanguage = writable<string | null>(null);

	function markDirty() {
		unsaved.set(true);
		unpublished.set(true);
	}

	function setError(key: string, message: string) {
		errors.update((map) => new Map(map).set(key, message));
	}

	function clearError(key: string) {
		errors.update((map) => {
			const next = new Map(map);
			next.delete(key);
			return next;
		});
	}

	function get<T>(store: Writable<T>): T {
		let value: T;
		store.subscribe((v) => (value = v))();
		return value!;
	}

	/** Map every requirement node in the tree, including top-level entries */
	function updateAllRequirements(fn: (req: BuilderNode) => BuilderNode) {
		rootNodes.update((s) => mapRequirements(s, fn));
	}

	/** Find a requirement anywhere in the tree, including top-level entries */
	function findReqGlobal(nodeId: string): BuilderNode | null {
		return findRequirement(get(rootNodes), nodeId);
	}

	// --- Draft save (explicit, triggered by Save button) ---

	let currentSave: Promise<boolean> | null = null;

	async function flushDraft(): Promise<boolean> {
		// Fields commit on blur. Whatever triggered the save (a button some
		// browsers do not focus on click, a publish), commit the field being
		// edited first, or its value is not in what gets saved.
		if (typeof document !== 'undefined' && document.activeElement instanceof HTMLElement) {
			document.activeElement.blur();
		}
		// Coalesce concurrent calls: a publish clicked while a Ctrl+S save is
		// still in flight must await that save's outcome rather than fail.
		if (currentSave) return currentSave;
		currentSave = (async () => {
			saving.set(true);
			try {
				const draft = serializeDraft(get(framework), get(rootNodes));
				(draft as any)._dirty = true; // mark draft as having user changes
				const { urn_map: urnMap } = await apiSaveDraft(apiTarget, draft);
				if (urnMap && Object.keys(urnMap).length) {
					rootNodes.update((nodes) => {
						// The server rewrote the conditions it stored; keep in step.
						return rebaseNodeConditions(applyUrnMap(nodes, urnMap), urnMap);
					});
					framework.update((fw) => {
						const subject = fw.subject_question_urn;
						const mapped = subject ? urnMap[subject.toLowerCase()] : undefined;
						const outcomes = Array.isArray(fw.outcomes_definition)
							? fw.outcomes_definition.map((rule) => ({
									...rule,
									expression: rebaseExpression(rule.expression, urnMap) ?? rule.expression
								}))
							: fw.outcomes_definition;
						return {
							...fw,
							...(mapped ? { subject_question_urn: mapped } : {}),
							outcomes_definition: outcomes
						};
					});
				}
				unsaved.set(false); // saved to draft, but still unpublished
				clearError('save-draft');
				return true;
			} catch (e) {
				console.error('[FrameworkBuilder] Draft save failed:', e);
				setError('save-draft', describeSaveError(e));
				return false;
			} finally {
				saving.set(false);
			}
		})();
		try {
			return await currentSave;
		} finally {
			currentSave = null;
		}
	}

	function destroy() {
		// No cleanup needed — saves are now explicit
	}

	// --- Unified node CRUD ---

	function presetDefaults(
		preset: NodePreset
	): Pick<RequirementNode, 'assessable' | 'display_mode'> {
		switch (preset) {
			case 'group':
				return { assessable: false, display_mode: 'default' };
			case 'requirement':
				return { assessable: true, display_mode: 'default' };
			case 'splash':
				return { assessable: false, display_mode: 'splash' };
			case 'blank':
			default:
				return { assessable: false, display_mode: 'default' };
		}
	}

	function addNode(opts: { parent: string | null; preset?: NodePreset; afterIndex?: number }) {
		const preset = opts.preset ?? 'blank';
		const defaults = presetDefaults(preset);

		const roots = get(rootNodes);
		let parentBn: BuilderNode | null = null;
		// Flat pages: a parent would nest one page under another.
		if (opts.parent && mode !== 'quick_form') {
			for (const r of roots) {
				const found = findRequirement([r], opts.parent);
				if (found) {
					parentBn = found;
					break;
				}
			}
		}
		const siblings = parentBn ? parentBn.children : roots;
		const order =
			opts.afterIndex !== undefined ? (opts.afterIndex + 1) * 100 + 50 : siblings.length * 100;
		const depth = parentBn ? parentBn.depth + 1 : 0;

		const parentRefId = parentBn?.node.ref_id ?? null;
		const siblingRefIds = siblings.map((s) => s.node.ref_id);
		const refId = computeRefId(siblingRefIds, parentRefId, parentBn ? 'requirement' : 'section');
		// node_id must be unique across the whole framework (not just siblings),
		// otherwise it can clash with a node that was renamed or moved away.
		const nodeId = uniqueNodeId(refId, collectNodeIds(get(rootNodes), 'req_node'));

		const newId = crypto.randomUUID();
		const newNode: RequirementNode = {
			id: newId,
			// Quick form pages live under qf_page, as the server stores them.
			urn: generateUrn(
				mode === 'quick_form' ? 'qf_page' : 'req_node',
				getFwSlug(),
				nodeId,
				getUrnNs()
			),
			ref_id: refId,
			name: null,
			description: null,
			annotation: null,
			parent_urn: parentBn?.node.urn ?? null,
			order_id: order,
			assessable: mode === 'quick_form' ? true : defaults.assessable,
			implementation_groups: null,
			visibility_expression: null,
			typical_evidence: null,
			evidence_required: false,
			weight: 1,
			importance: '',
			display_mode: defaults.display_mode,
			threats: [],
			reference_controls: [],
			framework: frameworkId,
			folder: folderId
		};
		const newBn: BuilderNode = { node: newNode, questions: [], children: [], depth };

		if (parentBn) {
			rootNodes.update((tree) =>
				tree.map((r) => {
					// Parent is this root node directly
					if (r.node.id === parentBn!.node.id) {
						return { ...r, children: [...r.children, newBn] };
					}
					// Parent is somewhere in this root's subtree
					return {
						...r,
						children: addChildToRequirement(r.children, parentBn!.node.id, newBn)
					};
				})
			);
		} else {
			const idx = opts.afterIndex !== undefined ? opts.afterIndex + 1 : roots.length;
			rootNodes.update((tree) => [...tree.slice(0, idx), newBn, ...tree.slice(idx)]);
		}
		markDirty();
	}

	function deleteNode(nodeId: string) {
		rootNodes.update((tree) => removeRequirement(tree, nodeId));
		markDirty();
	}

	function reorderNodes(parentNodeId: string | null, fromIndex: number, toIndex: number) {
		if (fromIndex === toIndex) return;
		if (parentNodeId === null) {
			rootNodes.update((tree) => {
				const copy = [...tree];
				const [moved] = copy.splice(fromIndex, 1);
				copy.splice(toIndex, 0, moved);
				return copy.map((bn, i) => ({ ...bn, node: { ...bn.node, order_id: i * 100 } }));
			});
		} else {
			rootNodes.update((tree) =>
				tree.map((r) => ({
					...r,
					children: updateRequirementById(r.children, parentNodeId, (b) => {
						const kids = [...b.children];
						const [moved] = kids.splice(fromIndex, 1);
						kids.splice(toIndex, 0, moved);
						return {
							...b,
							children: kids.map((k, i) => ({ ...k, node: { ...k.node, order_id: i * 100 } }))
						};
					})
				}))
			);
		}
		markDirty();
	}

	// --- Indent / Outdent / Toggle Assessable ---

	/** Recursively update the depth field on a subtree after reparenting */
	function reDepth(nodes: BuilderNode[], depth: number): BuilderNode[] {
		return nodes.map((n) => ({ ...n, depth, children: reDepth(n.children, depth + 1) }));
	}

	/**
	 * Indent a node: nest it as the last child of its previous sibling.
	 * Returns true if the tree was mutated.
	 */
	function indentNode(nodeId: string): boolean {
		// Quick-form pages are a flat list, not a tree.
		if (mode === 'quick_form') return false;
		let changed = false;
		rootNodes.update((tree) => {
			function recurse(list: BuilderNode[]): BuilderNode[] {
				const idx = list.findIndex((b) => b.node.id === nodeId);
				if (idx > 0) {
					// Found at this level and there is a previous sibling
					const node = list[idx];
					const prev = list[idx - 1];
					const newParentUrn = prev.node.urn;
					const newDepth = prev.depth + 1;
					const moved: BuilderNode = {
						...node,
						depth: newDepth,
						node: {
							...node.node,
							parent_urn: newParentUrn,
							order_id: prev.children.length * 100
						},
						children: reDepth(node.children, newDepth + 1)
					};
					changed = true;
					return list
						.map((b, i) => (i === idx - 1 ? { ...b, children: [...b.children, moved] } : b))
						.filter((_, i) => i !== idx);
				}
				if (idx === 0) {
					// First sibling — can't indent; but still recurse into children of all items
					return list.map((b) => ({ ...b, children: recurse(b.children) }));
				}
				// Not found at this level — recurse into children
				return list.map((b) => ({ ...b, children: recurse(b.children) }));
			}
			return recurse(tree);
		});
		if (changed) markDirty();
		return changed;
	}

	/**
	 * Outdent a node: promote it to be a sibling of its parent, placed right after the parent.
	 * Returns true if the tree was mutated.
	 */
	function outdentNode(nodeId: string): boolean {
		if (mode === 'quick_form') return false;
		let changed = false;
		rootNodes.update((tree) => {
			// Phase 1: locate the node's parent chain
			type Hit = { parentChain: BuilderNode[]; idx: number };
			let hit: Hit | null = null;

			function locate(list: BuilderNode[], chain: BuilderNode[]) {
				for (let i = 0; i < list.length; i++) {
					if (list[i].node.id === nodeId) {
						hit = { parentChain: chain, idx: i };
						return;
					}
					locate(list[i].children, [...chain, list[i]]);
					if (hit) return;
				}
			}
			locate(tree, []);

			// No-op if not found or already a root node
			if (!hit || hit.parentChain.length === 0) return tree;

			const parent = hit.parentChain[hit.parentChain.length - 1];
			const grandparent =
				hit.parentChain.length > 1 ? hit.parentChain[hit.parentChain.length - 2] : null;

			const node = parent.children[hit.idx];
			const newParentUrn = grandparent ? grandparent.node.urn : null;
			const newDepth = parent.depth; // promoted one level up

			const moved: BuilderNode = {
				...node,
				depth: newDepth,
				node: {
					...node.node,
					parent_urn: newParentUrn,
					order_id: 0 // will be recomputed below
				},
				children: reDepth(node.children, newDepth + 1)
			};

			// Phase 2: remove the node from its current parent (walk the chain)
			function walk(list: BuilderNode[], level: number): BuilderNode[] {
				return list.flatMap((b) => {
					const isInChain = level < hit!.parentChain.length && b === hit!.parentChain[level];
					if (isInChain) {
						const nextChildren =
							level === hit!.parentChain.length - 1
								? // This is `parent`: strip the moved node and reindex
									b.children
										.filter((_, i) => i !== hit!.idx)
										.map((c, i) => ({ ...c, node: { ...c.node, order_id: i * 100 } }))
								: walk(b.children, level + 1);
						return [{ ...b, children: nextChildren }];
					}
					return [b];
				});
			}

			const withoutTarget = walk(tree, 0);

			// Phase 3: splice `moved` into grandparent's children (or root list) after `parent`
			if (grandparent === null) {
				const parentIdx = withoutTarget.findIndex((b) => b.node.id === parent.node.id);
				const result = [
					...withoutTarget.slice(0, parentIdx + 1),
					moved,
					...withoutTarget.slice(parentIdx + 1)
				];
				changed = true;
				return result.map((b, i) => ({ ...b, node: { ...b.node, order_id: i * 100 } }));
			}

			function insertInGrandparent(list: BuilderNode[]): BuilderNode[] {
				return list.map((b) => {
					if (b.node.id === grandparent!.node.id) {
						const parentIdx = b.children.findIndex((c) => c.node.id === parent.node.id);
						const newChildren = [
							...b.children.slice(0, parentIdx + 1),
							moved,
							...b.children.slice(parentIdx + 1)
						].map((c, i) => ({ ...c, node: { ...c.node, order_id: i * 100 } }));
						return { ...b, children: newChildren };
					}
					return { ...b, children: insertInGrandparent(b.children) };
				});
			}

			changed = true;
			return insertInGrandparent(withoutTarget);
		});
		if (changed) markDirty();
		return changed;
	}

	/**
	 * Toggle the `assessable` flag on a node.
	 */
	function toggleAssessable(nodeId: string) {
		// Quick-form pages are created assessable and stay that way.
		if (mode === 'quick_form') return;
		// Find current value across the full tree (including roots)
		let current: boolean | null = null;
		const roots = get(rootNodes);
		function findAssessable(list: BuilderNode[]) {
			for (const b of list) {
				if (b.node.id === nodeId) {
					current = b.node.assessable;
					return;
				}
				findAssessable(b.children);
				if (current !== null) return;
			}
		}
		findAssessable(roots);
		if (current === null) return;
		updateNode(nodeId, { assessable: !current });
	}

	/**
	 * Change a node's display mode. Splash screens are never assessable, so
	 * switching to splash also clears the flag (the assessable checkbox is
	 * hidden in splash mode and a stale true would be invisible).
	 */
	function setDisplayMode(nodeId: string, mode: 'default' | 'splash') {
		updateNode(
			nodeId,
			mode === 'splash' ? { display_mode: mode, assessable: false } : { display_mode: mode }
		);
	}

	// --- Node update ---

	function updateNode(nodeId: string, patch: Record<string, unknown>) {
		rootNodes.update((s) =>
			s.map((sec) => ({
				...sec,
				node: sec.node.id === nodeId ? { ...sec.node, ...patch } : sec.node,
				children: mapRequirements(sec.children, (req) => ({
					...req,
					node: req.node.id === nodeId ? { ...req.node, ...patch } : req.node
				}))
			}))
		);
		markDirty();
	}

	// --- Question CRUD (node ID-based) ---

	function addQuestion(reqNodeId: string, type: Question['type'] = 'text'): Question | undefined {
		const req = findReqGlobal(reqNodeId);
		if (!req) return;
		const order = req.questions.length * 100;
		const newId = crypto.randomUUID();

		const parentRefId = req.node.ref_id ?? null;
		const siblingRefIds = req.questions.map((bq) => bq.question.ref_id);
		const refId = computeRefId(siblingRefIds, parentRefId, 'question');
		const nodeId = uniqueNodeId(refId, collectNodeIds(get(rootNodes), 'question'));
		const urn = generateUrn('question', getFwSlug(), nodeId, getUrnNs());

		const newQuestion: Question = {
			id: newId,
			urn,
			ref_id: refId,
			text: '',
			annotation: null,
			type,
			config: null,
			depends_on: null,
			order,
			weight: 1,
			required: true,
			folder: folderId,
			requirement_node: reqNodeId,
			choices: []
		};
		rootNodes.update((s) =>
			updateRequirementById(s, reqNodeId, (r) => ({
				...r,
				questions: [...r.questions, { question: newQuestion }]
			}))
		);
		markDirty();
		return newQuestion;
	}

	function updateQuestion(questionId: string, patch: Record<string, unknown>) {
		updateAllRequirements((req) => ({
			...req,
			questions: req.questions.map((q) => ({
				...q,
				question: q.question.id === questionId ? { ...q.question, ...patch } : q.question
			}))
		}));
		markDirty();
	}

	function deleteQuestion(reqNodeId: string, qIndex: number) {
		const req = findReqGlobal(reqNodeId);
		const q = req?.questions[qIndex];
		if (!q) return;
		rootNodes.update((s) =>
			updateRequirementById(s, reqNodeId, (r) => ({
				...r,
				questions: r.questions.filter((_, i) => i !== qIndex)
			}))
		);
		markDirty();
	}

	// --- Choice CRUD (node ID-based) ---

	function addChoice(reqNodeId: string, qIndex: number) {
		const req = findReqGlobal(reqNodeId);
		const q = req?.questions[qIndex];
		if (!q) return;
		const order = q.question.choices.length * 100;
		const newId = crypto.randomUUID();

		const parentRefId = q.question.ref_id ?? null;
		const siblingRefIds = q.question.choices.map((c) => c.ref_id);
		const refId = computeRefId(siblingRefIds, parentRefId, 'choice');
		const nodeId = uniqueNodeId(refId, collectNodeIds(get(rootNodes), 'question_choice'));

		const newChoice: QuestionChoice = {
			id: newId,
			urn: generateUrn('question_choice', getFwSlug(), nodeId, getUrnNs()),
			ref_id: refId,
			value: '',
			annotation: null,
			add_score: null,
			compute_result: null,
			order,
			description: null,
			color: null,
			select_implementation_groups: null,
			folder: folderId,
			question: q.question.id
		};
		rootNodes.update((s) =>
			updateRequirementById(s, reqNodeId, (r) => ({
				...r,
				questions: r.questions.map((qq, i) =>
					i === qIndex
						? {
								...qq,
								question: {
									...qq.question,
									choices: [...qq.question.choices, newChoice]
								}
							}
						: qq
				)
			}))
		);
		markDirty();
	}

	function updateChoice(choiceId: string, patch: Record<string, unknown>) {
		updateAllRequirements((req) => ({
			...req,
			questions: req.questions.map((q) => ({
				...q,
				question: {
					...q.question,
					choices: q.question.choices.map((c) => (c.id === choiceId ? { ...c, ...patch } : c))
				}
			}))
		}));
		markDirty();
	}

	function deleteChoice(reqNodeId: string, qIndex: number, choiceIndex: number) {
		const req = findReqGlobal(reqNodeId);
		const choice = req?.questions[qIndex]?.question.choices[choiceIndex];
		if (!choice) return;
		rootNodes.update((s) =>
			updateRequirementById(s, reqNodeId, (r) => ({
				...r,
				questions: r.questions.map((qq, i) =>
					i === qIndex
						? {
								...qq,
								question: {
									...qq.question,
									choices: qq.question.choices.filter((_, ci) => ci !== choiceIndex)
								}
							}
						: qq
				)
			}))
		);
		markDirty();
	}

	// --- Reorder ---

	function reorderQuestions(reqNodeId: string, fromIndex: number, toIndex: number) {
		if (fromIndex === toIndex) return;
		rootNodes.update((s) =>
			updateRequirementById(s, reqNodeId, (r) => {
				const qs = [...r.questions];
				const [moved] = qs.splice(fromIndex, 1);
				qs.splice(toIndex, 0, moved);
				return {
					...r,
					questions: qs.map((q, i) => ({
						...q,
						question: { ...q.question, order: i * 100 }
					}))
				};
			})
		);
		markDirty();
	}

	function reorderChoices(reqNodeId: string, qIndex: number, fromIndex: number, toIndex: number) {
		if (fromIndex === toIndex) return;
		rootNodes.update((s) =>
			updateRequirementById(s, reqNodeId, (r) => ({
				...r,
				questions: r.questions.map((qq, i) => {
					if (i !== qIndex) return qq;
					const choices = [...qq.question.choices];
					const [moved] = choices.splice(fromIndex, 1);
					choices.splice(toIndex, 0, moved);
					return {
						...qq,
						question: {
							...qq.question,
							choices: choices.map((c, ci) => ({ ...c, order: ci * 100 }))
						}
					};
				})
			}))
		);
		markDirty();
	}

	function doUpdateFramework(patch: Record<string, unknown>) {
		const oldNs = get(framework).urn_namespace || 'custom';
		const oldSlug = getFwSlug();
		framework.update((f) => ({ ...f, ...patch }) as Framework);
		const newNs = getUrnNs();
		const newSlug = getFwSlug();
		// A namespace / ref_id change (or a name change while ref_id is empty,
		// since the slug is name-derived then) must propagate to every stored
		// child URN — mirroring the backend rewrite on publish. Without this the
		// draft carries mixed slugs: stale URNs in the UI, and a publish-time
		// rewrite that can collapse two of them onto one URN. Skipped once
		// compliance assessments exist, when URNs are locked.
		if ((newNs !== oldNs || newSlug !== oldSlug) && !get(framework).has_compliance_assessments) {
			rootNodes.update((nodes) => rewriteTreeUrns(nodes, newNs, newSlug));
			// The subject names a question by URN: it follows its question.
			framework.update((f) =>
				f.subject_question_urn
					? { ...f, subject_question_urn: rewriteUrnNsSlug(f.subject_question_urn, newNs, newSlug) }
					: f
			);
		}
		markDirty();
	}

	function setActiveLanguage(lang: string | null) {
		activeLanguage.set(lang);
	}

	function addLanguage(lang: string) {
		const code = lang.trim().toLowerCase();
		if (!code) return;
		framework.update((f) => {
			const langs = new Set(f.available_languages ?? []);
			langs.add(code);
			return { ...f, available_languages: [...langs].sort() };
		});
		markDirty();
	}

	function removeLanguage(lang: string) {
		framework.update((f) => ({
			...f,
			available_languages: (f.available_languages ?? []).filter((l) => l !== lang)
		}));
		// Deselect if currently active
		const currentLang = get(activeLanguage);
		if (currentLang === lang) activeLanguage.set(null);
		markDirty();
	}

	function translatedLabels(translation: unknown): Record<string, string> {
		return (
			(translation as { decision_labels?: Record<string, string> } | undefined)?.decision_labels ??
			{}
		);
	}

	function setBaseLocale(newLocale: string) {
		const fw = get(framework);
		const oldLocale = fw.locale ?? 'en';
		if (newLocale === oldLocale) return;

		// --- Swap framework meta fields ---
		const fwTrans = { ...fw.translations };
		// Demote current base fields into translations[oldLocale]
		const demoted: Record<string, unknown> = {};
		if (fw.name) demoted.name = fw.name;
		if (fw.description) demoted.description = fw.description;
		if (fw.annotation) demoted.annotation = fw.annotation;
		if (fw.use_when) demoted.use_when = fw.use_when;
		// A pair the base does not define may still be kept as a translation of this locale.
		const baseLabels = fw.decision_labels ?? {};
		const demotedLabels = { ...translatedLabels(fwTrans[oldLocale]), ...baseLabels };
		if (Object.keys(demotedLabels).length) demoted.decision_labels = demotedLabels;
		fwTrans[oldLocale] = demoted as Record<string, string>;
		// Promote translations[newLocale] to base fields
		const promoted = fwTrans[newLocale] ?? {};
		delete fwTrans[newLocale];
		// Every language falls back to the base labels: a pair only becomes the base wording
		// when the old base had one, else readers of other languages would get this one.
		const nextLabels: Record<string, string> = { ...baseLabels };
		const keptLabels: Record<string, string> = {};
		for (const [key, label] of Object.entries(translatedLabels(promoted))) {
			(key in baseLabels ? nextLabels : keptLabels)[key] = label;
		}
		if (Object.keys(keptLabels).length) {
			fwTrans[newLocale] = { decision_labels: keptLabels } as unknown as Record<string, string>;
		}

		// Swap nested translations in scores_definition entries
		const swappedScores = swapJsonEntryTranslations(fw.scores_definition, oldLocale, newLocale, [
			'name',
			'description'
		]);
		// Swap nested translations in implementation_groups_definition entries
		const swappedIgs = swapJsonArrayTranslations(
			fw.implementation_groups_definition,
			oldLocale,
			newLocale,
			['name', 'description']
		);
		// Swap nested translations in outcomes_definition entries, and in a rating's levels
		// (a staircase's levels are implementation group ids, with nothing to translate)
		const swappedOutcomes = swapJsonArrayTranslations(
			fw.outcomes_definition as Record<string, unknown>[] | null,
			oldLocale,
			newLocale,
			['annotation', 'label', 'section_label', 'floor_label']
		)?.map((rule) =>
			rule.kind === 'rating' && Array.isArray(rule.levels)
				? {
						...rule,
						levels: swapJsonArrayTranslations(rule.levels, oldLocale, newLocale, ['label'])
					}
				: rule
		);
		// Swap nested translations in scales_definition entries and their levels
		const swappedScales = (
			swapJsonArrayTranslations(
				(fw.scales_definition ?? []) as unknown as Record<string, unknown>[],
				oldLocale,
				newLocale,
				['label']
			) ?? []
		).map((scale) => ({
			...scale,
			levels: swapJsonArrayTranslations(
				(scale.levels ?? []) as Record<string, unknown>[],
				oldLocale,
				newLocale,
				['label', 'description']
			)
		})) as unknown as Scale[];

		// Update available_languages
		const langs = new Set(fw.available_languages ?? []);
		langs.delete(newLocale);
		langs.add(oldLocale);

		framework.update((f) => ({
			...f,
			locale: newLocale,
			name: promoted.name || f.name,
			description: promoted.description || f.description,
			annotation: promoted.annotation || f.annotation,
			// Never the old language's: without one, the description is shown.
			use_when: promoted.use_when || null,
			decision_labels: nextLabels,
			translations: fwTrans,
			scores_definition: swappedScores,
			implementation_groups_definition: swappedIgs,
			outcomes_definition: swappedOutcomes as unknown as typeof f.outcomes_definition,
			scales_definition: swappedScales,
			available_languages: [...langs].sort()
		}));

		// --- Swap all node/question/choice fields ---
		rootNodes.update((secs) => swapReqFields(secs, oldLocale, newLocale));

		// If we were translating into the new base, deselect
		const currentLang = get(activeLanguage);
		if (currentLang === newLocale) activeLanguage.set(null);
		markDirty();
	}

	/** Swap base ↔ translation fields on a RequirementNode */
	function swapNodeFields(
		node: RequirementNode,
		oldLocale: string,
		newLocale: string
	): RequirementNode {
		const trans = { ...node.translations };
		// Demote current base fields
		const demoted: Record<string, string> = {};
		if (node.name) demoted.name = node.name;
		if (node.description) demoted.description = node.description;
		if (node.annotation) demoted.annotation = node.annotation;
		if (node.typical_evidence) demoted.typical_evidence = node.typical_evidence;
		trans[oldLocale] = demoted;
		// Promote new locale
		const promoted = trans[newLocale] ?? {};
		delete trans[newLocale];
		return {
			...node,
			name: promoted.name || node.name,
			description: promoted.description || node.description,
			annotation: promoted.annotation || node.annotation,
			typical_evidence: promoted.typical_evidence || node.typical_evidence,
			translations: trans
		};
	}

	/** Swap base ↔ translation fields on a Question */
	function swapQuestionFields(q: Question, oldLocale: string, newLocale: string): Question {
		const trans = { ...q.translations };
		const demoted: Record<string, string> = {};
		if (q.text) demoted.text = q.text;
		trans[oldLocale] = demoted;
		const promoted = trans[newLocale] ?? {};
		delete trans[newLocale];
		return {
			...q,
			text: promoted.text || q.text,
			translations: trans,
			choices: q.choices.map((c) => swapChoiceFields(c, oldLocale, newLocale))
		};
	}

	/** Swap base ↔ translation fields on a QuestionChoice */
	function swapChoiceFields(
		c: QuestionChoice,
		oldLocale: string,
		newLocale: string
	): QuestionChoice {
		const trans = { ...c.translations };
		const demoted: Record<string, string> = {};
		if (c.value) demoted.value = c.value;
		if (c.description) demoted.description = c.description;
		trans[oldLocale] = demoted;
		const promoted = trans[newLocale] ?? {};
		delete trans[newLocale];
		return {
			...c,
			value: promoted.value || c.value,
			description: promoted.description || c.description,
			translations: trans
		};
	}

	/** Recursively swap fields on all requirements */
	function swapReqFields(reqs: BuilderNode[], oldLocale: string, newLocale: string): BuilderNode[] {
		return reqs.map((req) => ({
			...req,
			node: swapNodeFields(req.node, oldLocale, newLocale),
			questions: req.questions.map((bq) => ({
				...bq,
				question: swapQuestionFields(bq.question, oldLocale, newLocale)
			})),
			children: swapReqFields(req.children, oldLocale, newLocale)
		}));
	}

	/**
	 * Swap translations in a scores_definition JSON (handles both array and {scale:[...]} shapes).
	 * Each entry has name/description + nested translations.
	 */
	function swapJsonEntryTranslations(
		def: Record<string, unknown> | null,
		oldLocale: string,
		newLocale: string,
		fields: string[]
	): Record<string, unknown> | null {
		if (!def) return def;
		if (Array.isArray(def)) {
			return def.map((e) =>
				swapSingleEntryTranslations(e as Record<string, unknown>, oldLocale, newLocale, fields)
			) as unknown as Record<string, unknown>;
		}
		if ('scale' in def && Array.isArray(def.scale)) {
			return {
				...def,
				scale: (def.scale as Record<string, unknown>[]).map((e) =>
					swapSingleEntryTranslations(e, oldLocale, newLocale, fields)
				)
			};
		}
		return def;
	}

	/** Swap translations in an array of JSON objects (IG defs, outcome defs) */
	function swapJsonArrayTranslations(
		arr: Record<string, unknown>[] | null,
		oldLocale: string,
		newLocale: string,
		fields: string[]
	): Record<string, unknown>[] | null {
		if (!arr) return arr;
		return arr.map((e) => swapSingleEntryTranslations(e, oldLocale, newLocale, fields));
	}

	/** Swap base ↔ translation on a single JSON entry with a translations sub-dict */
	function swapSingleEntryTranslations(
		entry: Record<string, unknown>,
		oldLocale: string,
		newLocale: string,
		fields: string[]
	): Record<string, unknown> {
		const trans = { ...(entry.translations as Record<string, Record<string, string>>) };
		// Demote current base fields
		const demoted: Record<string, string> = {};
		for (const f of fields) {
			if (entry[f]) demoted[f] = entry[f] as string;
		}
		trans[oldLocale] = demoted;
		// Promote new locale
		const promoted = trans[newLocale] ?? {};
		delete trans[newLocale];
		const result = { ...entry, translations: trans };
		for (const f of fields) {
			if (promoted[f]) result[f] = promoted[f];
		}
		return result;
	}

	function getTranslationProgress(lang: string): { translated: number; total: number } {
		let total = 0;
		let translated = 0;
		const secs = get(rootNodes);

		function checkNode(node: RequirementNode) {
			if (node.name) {
				total++;
				if (node.translations?.[lang]?.name) translated++;
			}
		}

		function walkReqs(reqs: BuilderNode[]) {
			for (const req of reqs) {
				checkNode(req.node);
				for (const bq of req.questions) {
					if (bq.question.text) {
						total++;
						if (bq.question.translations?.[lang]?.text) translated++;
					}
					for (const c of bq.question.choices) {
						if (c.value) {
							total++;
							if (c.translations?.[lang]?.value) translated++;
						}
					}
				}
				walkReqs(req.children);
			}
		}

		walkReqs(secs);
		return { translated, total };
	}

	function copyFromBase(lang: string) {
		rootNodes.update((secs) => copyReqTranslations(secs, lang));
		markDirty();
	}

	function copyNodeTranslations(node: RequirementNode, lang: string): RequirementNode {
		const fields: Record<string, string> = {};
		if (node.name) fields.name = node.name;
		if (node.description) fields.description = node.description;
		if (node.annotation) fields.annotation = node.annotation;
		if (node.typical_evidence) fields.typical_evidence = node.typical_evidence;
		if (Object.keys(fields).length === 0) return node;
		const existing = node.translations?.[lang] ?? {};
		// Only copy fields that are not already translated
		const merged: Record<string, string> = { ...fields };
		for (const [k, v] of Object.entries(existing)) {
			if (v) merged[k] = v;
		}
		return { ...node, translations: { ...node.translations, [lang]: merged } };
	}

	function copyReqTranslations(reqs: BuilderNode[], lang: string): BuilderNode[] {
		return reqs.map((req) => ({
			...req,
			node: copyNodeTranslations(req.node, lang),
			questions: req.questions.map((bq) => ({
				...bq,
				question: copyQuestionTranslations(bq.question, lang)
			})),
			children: copyReqTranslations(req.children, lang)
		}));
	}

	function copyQuestionTranslations(q: Question, lang: string): Question {
		const fields: Record<string, string> = {};
		if (q.text) fields.text = q.text;
		if (Object.keys(fields).length === 0 && q.choices.length === 0) return q;
		const existing = q.translations?.[lang] ?? {};
		const merged: Record<string, string> = { ...fields };
		for (const [k, v] of Object.entries(existing)) {
			if (v) merged[k] = v;
		}
		return {
			...q,
			translations:
				Object.keys(merged).length > 0 ? { ...q.translations, [lang]: merged } : q.translations,
			choices: q.choices.map((c) => {
				const cFields: Record<string, string> = {};
				if (c.value) cFields.value = c.value;
				if (c.description) cFields.description = c.description;
				if (Object.keys(cFields).length === 0) return c;
				const cExisting = c.translations?.[lang] ?? {};
				const cMerged: Record<string, string> = { ...cFields };
				for (const [k, v] of Object.entries(cExisting)) {
					if (v) cMerged[k] = v;
				}
				return { ...c, translations: { ...c.translations, [lang]: cMerged } };
			})
		};
	}

	return {
		apiTarget,
		mode,
		framework,
		rootNodes,
		saving,
		errors,
		activeSection,
		hasPendingFlush,
		unsaved,
		unpublished,
		isScrolling,
		clearError,

		addNode,
		deleteNode,
		reorderNodes,
		indentNode,
		outdentNode,
		toggleAssessable,
		setDisplayMode,

		updateNode,
		addQuestion,
		updateQuestion,
		deleteQuestion,
		addChoice,
		updateChoice,
		deleteChoice,
		reorderQuestions,
		reorderChoices,
		updateFramework: doUpdateFramework,
		activeLanguage,
		setActiveLanguage,
		getTranslationProgress,
		copyFromBase,
		addLanguage,
		removeLanguage,
		setBaseLocale,
		flushDraft,
		destroy
	};
}

/** Same rule as Framework.scoring_defaults_problem: the i18n key of what audits
 *  would refuse, if any. */
export function scoringDefaultsProblem(fw: Framework): string | null {
	const target = fw.target_score ?? null;
	const groupTargets = (fw.implementation_groups_definition ?? [])
		.map((group) => (group as Record<string, unknown>).target_score as number | null | undefined)
		.filter((value): value is number => value != null);
	if (target === null && (fw.anchor_na_to_target || groupTargets.length)) {
		return 'targetScoreRequired';
	}
	const targets = target === null ? groupTargets : [target, ...groupTargets];
	return targets.some((value) => value < fw.min_score || value > fw.max_score)
		? 'targetScoreOutOfRange'
		: null;
}

export function setBuilderContext(store: BuilderStore) {
	setContext(CONTEXT_KEY, store);
}

export function getBuilderContext(): BuilderStore {
	return getContext<BuilderStore>(CONTEXT_KEY);
}

/** A rating's grid sized to its two dimensions: one row per level of the first (low
 *  to high), one cell per level of the second, unknown or missing cells set to the
 *  first level. */
export function fitGrid(rule: OutcomeRule, scales: Scale[]): string[][] {
	const size = (ref?: string) => scales.find((s) => s.ref_id === ref)?.levels.length ?? 0;
	const levels = (rule.levels ?? []).map((l) => l.ref_id);
	const fallback = levels[0] ?? '';
	const [rows, cells] = rule.dimensions ?? [];
	return Array.from({ length: size(rows) }, (_, yi) =>
		Array.from({ length: size(cells) }, (_, xi) => {
			const cell = rule.grid?.[yi]?.[xi];
			return cell && levels.includes(cell) ? cell : fallback;
		})
	);
}

const levelIds = (scales: Scale[], ref?: string) =>
	scales.find((s) => s.ref_id === ref)?.levels.map((l) => l.ref_id) ?? [];

/** A rating's grid carried onto edited scales: each cell keeps its level by the ids
 *  of its row and column levels, so deleting or reordering a level moves its row
 *  instead of shifting every row after it. */
export function remapGrid(rule: OutcomeRule, before: Scale[], after: Scale[]): string[][] {
	const [rows, cells] = rule.dimensions ?? [];
	const oldRows = levelIds(before, rows);
	const oldCells = levelIds(before, cells);
	const grid = levelIds(after, rows).map((r) =>
		levelIds(after, cells).map((c) => rule.grid?.[oldRows.indexOf(r)]?.[oldCells.indexOf(c)] ?? '')
	);
	return fitGrid({ ...rule, grid }, after);
}

const cellTerm = (dim: string, level: string) => `dims.${dim}.level == "${level}"`;
const CELL = /^\(?dims\.(\w+)\.level == "([^"]*)" && dims\.(\w+)\.level == "([^"]*)"\)?$/;

/** The rules a grid amounts to, one per level it uses: switching to rules, or adding
 *  a dimension, keeps the classification instead of dropping it. */
export function gridToRules(rule: OutcomeRule, scales: Scale[]): { level: string; when: string }[] {
	const [rows, cells] = rule.dimensions ?? [];
	const grid = fitGrid(rule, scales);
	const rowIds = levelIds(scales, rows);
	const cellIds = levelIds(scales, cells);
	return (rule.levels ?? [])
		.map((level) => ({
			level: level.ref_id,
			when: grid
				.flatMap((row, yi) =>
					row.map((cell, xi) =>
						cell === level.ref_id
							? `(${cellTerm(rows, rowIds[yi])} && ${cellTerm(cells, cellIds[xi])})`
							: null
					)
				)
				.filter(Boolean)
				.join(' || ')
		}))
		.filter((r) => r.when);
}

/** The grid back from rules `gridToRules` wrote, or null when they say anything
 *  else (rules written by hand cannot be drawn without evaluating them). */
export function rulesToGrid(rule: OutcomeRule, scales: Scale[]): string[][] | null {
	const [rows, cells] = rule.dimensions ?? [];
	const rowIds = levelIds(scales, rows);
	const cellIds = levelIds(scales, cells);
	const grid: string[][] = rowIds.map(() => cellIds.map(() => ''));
	for (const { level, when } of rule.rules ?? []) {
		for (const part of when.split(' || ')) {
			const match = CELL.exec(part.trim());
			if (!match || match[1] !== rows || match[3] !== cells) return null;
			const yi = rowIds.indexOf(match[2]);
			const xi = cellIds.indexOf(match[4]);
			if (yi < 0 || xi < 0) return null;
			// The first rule that holds wins, as on the server.
			grid[yi][xi] ||= level;
		}
	}
	return fitGrid({ ...rule, grid }, scales);
}

/** What a staircase rule covers, as core/staircase.py counts it: the sections that get
 *  a level, and per level the requirements that must pass. */
export function staircaseCoverage(
	rule: OutcomeRule,
	roots: BuilderNode[]
): { sections: number; counts: number[] } {
	const levels = (rule.staircase_levels ?? []).map(String);
	const tagsBySection: string[][][] = [];
	const collect = (bn: BuilderNode, into: string[][]) => {
		if (bn.node.assessable) into.push((bn.node.implementation_groups ?? []).map(String));
		bn.children.forEach((c) => collect(c, into));
	};
	if (rule.per === 'depth_1') {
		for (const root of roots) {
			const tags: string[][] = [];
			collect(root, tags);
			tagsBySection.push(tags);
		}
	} else {
		const tags: string[][] = [];
		roots.forEach((r) => collect(r, tags));
		tagsBySection.push(tags);
	}
	const memberOf = (tags: string[], index: number) =>
		(rule.cumulative ? levels.slice(0, index + 1) : [levels[index]]).some((l) => tags.includes(l));
	const counts = levels.map((_, i) =>
		tagsBySection.reduce((sum, section) => sum + section.filter((t) => memberOf(t, i)).length, 0)
	);
	const sections = tagsBySection.filter((section) =>
		section.some((t) => levels.some((_, i) => memberOf(t, i)))
	).length;
	return { sections, counts };
}

export function levelsInGroupOrder(
	rules: OutcomeRule[],
	before: string[],
	after: string[]
): OutcomeRule[] {
	const removed = before.filter((id) => !after.includes(id));
	const added = after.filter((id) => !before.includes(id));
	const renamed =
		before.length === after.length && removed.length === 1 && added.length === 1
			? { [removed[0]]: added[0] }
			: {};
	return rules.map((rule) => {
		if (rule.kind !== 'staircase') return rule;
		const levels = (rule.staircase_levels ?? []).map((id) => renamed[String(id)] ?? String(id));
		const sorted = [...new Set(after.filter((id) => levels.includes(id)))];
		return { ...rule, staircase_levels: sorted };
	});
}
