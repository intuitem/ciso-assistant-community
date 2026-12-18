/**
 * The domain hierarchy as a flat, ordered list of rows: what a tree table renders.
 * Built from the `org_tree` endpoint, which already hides what the user may not see
 * and keeps the unreadable ancestors needed to connect the rest.
 */

/** A folder of the `org_tree` endpoint, with its sub-folders nested inside. */
export interface OrgTreeFolder {
	uuid: string;
	name: string;
	/** `GL`, `DO`, `PE` or `EN`. Perimeters, when the endpoint includes them, are `PERIMETER`. */
	content_type: string;
	/** Absent on the root, which the endpoint always returns. */
	viewable?: boolean;
	/** Objects filed directly in the folder (`with_counts=true`, viewable folders only). */
	content_count?: number;
	children?: OrgTreeFolder[];
}

export interface DomainTreeNode {
	id: string;
	name: string;
	contentType: string;
	/** False for an ancestor shown only to keep the tree connected. */
	viewable: boolean;
	parentId: string | null;
	/** 0 for the root. */
	depth: number;
	children: DomainTreeNode[];
	/** Folders below this one, at any depth. */
	descendantCount: number;
	/** Objects filed directly in the folder; undefined when the count is not known. */
	ownCount?: number;
	/** `ownCount` summed over the folder and every folder below it. */
	subtreeCount: number;
}

const FOLDER_TYPES = new Set(['GL', 'DO', 'PE', 'EN']);
/** Sub-domains first, then personal domains, third-party workspaces last. */
const TYPE_ORDER: Record<string, number> = { GL: 0, DO: 1, PE: 2, EN: 3 };

const byTypeThenName = (a: DomainTreeNode, b: DomainTreeNode) =>
	(TYPE_ORDER[a.contentType] ?? 9) - (TYPE_ORDER[b.contentType] ?? 9) ||
	a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' });

/**
 * Turn an `org_tree` response into nodes carrying their depth, parent and roll-ups.
 * `rootViewable`: the endpoint does not say whether the root itself is readable.
 */
export function buildDomainTree(
	root: OrgTreeFolder | null | undefined,
	{ rootViewable }: { rootViewable: boolean }
): DomainTreeNode | null {
	if (!root?.uuid) return null;
	const visit = (raw: OrgTreeFolder, parentId: string | null, depth: number): DomainTreeNode => {
		const node: DomainTreeNode = {
			id: raw.uuid,
			name: raw.name,
			contentType: raw.content_type,
			viewable: raw.viewable ?? rootViewable,
			parentId,
			depth,
			children: [],
			descendantCount: 0,
			ownCount: raw.content_count,
			subtreeCount: raw.content_count ?? 0
		};
		node.children = (raw.children ?? [])
			.filter((child) => FOLDER_TYPES.has(child.content_type))
			.map((child) => visit(child, node.id, depth + 1))
			.sort(byTypeThenName);
		for (const child of node.children) {
			node.descendantCount += 1 + child.descendantCount;
			node.subtreeCount += child.subtreeCount;
		}
		return node;
	};
	return visit(root, null, 0);
}

/** Every node of the tree, parents before their children. */
export function allNodes(root: DomainTreeNode | null): DomainTreeNode[] {
	if (!root) return [];
	const nodes: DomainTreeNode[] = [];
	const visit = (node: DomainTreeNode) => {
		nodes.push(node);
		node.children.forEach(visit);
	};
	visit(root);
	return nodes;
}

/**
 * The ids open on first display: everything while the tree is small, otherwise the
 * root only, so a large organisation opens on its top-level domains.
 */
export function initiallyExpanded(root: DomainTreeNode | null, maxNodes = 60): Set<string> {
	if (!root) return new Set();
	const nodes = allNodes(root);
	if (nodes.length > maxNodes) return new Set([root.id]);
	return new Set(nodes.filter((node) => node.children.length).map((node) => node.id));
}

export interface DomainTreeSearch {
	/** Nodes whose own text matches. */
	matches: Set<string>;
	/** The matches and the ancestors that lead to them. */
	shown: Set<string>;
}

/** Find the nodes matching every word of `query`. Null when the query is blank. */
export function searchDomainTree(
	root: DomainTreeNode | null,
	query: string,
	textOf: (node: DomainTreeNode) => string
): DomainTreeSearch | null {
	const words = query.toLowerCase().split(/\s+/).filter(Boolean);
	if (!root || !words.length) return null;
	const matches = new Set<string>();
	const shown = new Set<string>();
	const visit = (node: DomainTreeNode): boolean => {
		const text = textOf(node).toLowerCase();
		const isMatch = words.every((word) => text.includes(word));
		if (isMatch) matches.add(node.id);
		let leadsToMatch = false;
		for (const child of node.children) leadsToMatch = visit(child) || leadsToMatch;
		if (isMatch || leadsToMatch) shown.add(node.id);
		return isMatch || leadsToMatch;
	};
	visit(root);
	return { matches, shown };
}

/**
 * The rows on screen, in order. A search overrides the expansion state: it shows
 * its matches and the path to each, whatever was collapsed.
 */
export function visibleRows(
	root: DomainTreeNode | null,
	expanded: ReadonlySet<string>,
	search: DomainTreeSearch | null = null
): DomainTreeNode[] {
	if (!root) return [];
	const rows: DomainTreeNode[] = [];
	const visit = (node: DomainTreeNode) => {
		if (search && !search.shown.has(node.id)) return;
		rows.push(node);
		if (search || expanded.has(node.id)) node.children.forEach(visit);
	};
	visit(root);
	return rows;
}
