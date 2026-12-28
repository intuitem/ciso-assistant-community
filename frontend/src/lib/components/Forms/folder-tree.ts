import type { TreeNode } from '../FocusMode/FolderTreeNode.svelte';

export type FolderChoice = { id: string; name: string; path: string[] };

/**
 * The domain a required folder field starts on in focus mode: the focused one,
 * when a click could pick it (an accepted type, writable, outside the excluded
 * subtrees). The path lists its ancestors below the root, as a pick in the tree
 * does.
 */
export function focusDefault(
	tree: TreeNode,
	focusId: string | null | undefined,
	contentTypes: string[],
	excluded: ReadonlySet<string>
): FolderChoice | null {
	if (!focusId) return null;
	const find = (n: TreeNode, path: string[]): FolderChoice | null => {
		if (excluded.has(String(n.uuid))) return null;
		if (String(n.uuid) === String(focusId)) {
			const pickable = contentTypes.includes(n.content_type) && n.writable !== false;
			return pickable ? { id: String(n.uuid), name: n.name, path } : null;
		}
		const below = n === tree ? path : [...path, n.name];
		for (const child of n.children ?? []) {
			const found = find(child, below);
			if (found) return found;
		}
		return null;
	};
	return find(tree, []);
}

/**
 * Drop every third-party workspace (enclave) from an org tree, except the one holding
 * *keepId*: an object already filed there keeps its folder in the picker, and nothing
 * else is offered.
 */
export function keepOnlyEnclaveOf(
	node: TreeNode,
	keepId: string | null | undefined
): TreeNode | null {
	const keep = keepId ? String(keepId) : null;
	const holds = (n: TreeNode): boolean => String(n.uuid) === keep || (n.children ?? []).some(holds);
	if (node.content_type === 'EN' && !(keep && holds(node))) return null;
	if (!node.children) return node;
	return {
		...node,
		children: node.children
			.map((c) => keepOnlyEnclaveOf(c, keep))
			.filter((c): c is TreeNode => c !== null)
	};
}
