import type { Node } from './types';

export interface ImplementationGroup {
	ref_id: string;
	name?: string;
}

/** The groups an audit can be filtered on: its selected subset, or all of the framework's. */
export function availableImplementationGroups(
	definition: ImplementationGroup[] | null | undefined,
	selected: string[] | null | undefined
): ImplementationGroup[] {
	const groups = definition ?? [];
	return selected?.length ? groups.filter((group) => selected.includes(group.ref_id)) : groups;
}

/**
 * Whether the node or one of its descendants belongs to one of the groups. Hiding a node
 * hides its subtree, so a parent must stay as long as a requirement below it matches.
 */
export function matchesImplementationGroups(node: Node, groups: string[]): boolean {
	return (
		(node.implementation_groups ?? []).some((group) => groups.includes(group)) ||
		Object.values(node.children ?? {}).some((child) => matchesImplementationGroups(child, groups))
	);
}
