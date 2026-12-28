import { describe, expect, it } from 'vitest';
import {
	allNodes,
	buildDomainTree,
	initiallyExpanded,
	searchDomainTree,
	visibleRows,
	type OrgTreeFolder
} from './domain-tree';

const folder = (
	uuid: string,
	extra: Partial<OrgTreeFolder> = {},
	children: OrgTreeFolder[] = []
): OrgTreeFolder => ({
	uuid,
	name: uuid,
	content_type: 'DO',
	viewable: true,
	...extra,
	...(children.length ? { children } : {})
});

// Global ─┬─ Europe ─┬─ France ── Paris
//         │          └─ Germany
//         ├─ Asia (not viewable) ── Japan
//         └─ Vendors (enclave)
const orgTree: OrgTreeFolder = {
	uuid: 'global',
	name: 'Global',
	content_type: 'GL',
	content_count: 1,
	children: [
		folder('vendors', { content_type: 'EN', content_count: 2 }),
		folder('europe', { content_count: 3 }, [
			folder('germany', { content_count: 5 }),
			folder('france', { content_count: 4 }, [folder('paris', { content_count: 6 })])
		]),
		folder('asia', { viewable: false }, [folder('japan', { content_count: 7 })])
	]
};

const tree = () => buildDomainTree(orgTree, { rootViewable: true })!;
const ids = (nodes: { id: string }[]) => nodes.map((node) => node.id);

describe('buildDomainTree', () => {
	it('returns null without a tree', () => {
		expect(buildDomainTree(null, { rootViewable: true })).toBeNull();
	});

	it('orders domains by name, ahead of third-party workspaces', () => {
		expect(ids(tree().children)).toEqual(['asia', 'europe', 'vendors']);
		expect(ids(tree().children[1].children)).toEqual(['france', 'germany']);
	});

	it('keeps personal domains, between the domains and the workspaces', () => {
		const withPersonal: OrgTreeFolder = {
			...orgTree,
			children: [folder('ps-alice', { content_type: 'PE' }), ...orgTree.children!]
		};
		const root = buildDomainTree(withPersonal, { rootViewable: true })!;
		expect(ids(root.children)).toEqual(['asia', 'europe', 'ps-alice', 'vendors']);
	});

	it('sets depth and parent on every node', () => {
		const paris = allNodes(tree()).find((node) => node.id === 'paris')!;
		expect(paris.depth).toBe(3);
		expect(paris.parentId).toBe('france');
		expect(tree().parentId).toBeNull();
	});

	it('rolls up the folders and objects below each node', () => {
		const europe = tree().children[1];
		expect(europe.descendantCount).toBe(3);
		expect(europe.ownCount).toBe(3);
		expect(europe.subtreeCount).toBe(18);
		expect(tree().subtreeCount).toBe(28);
	});

	it('keeps an unreadable ancestor without a count of its own', () => {
		const asia = tree().children[0];
		expect(asia.viewable).toBe(false);
		expect(asia.ownCount).toBeUndefined();
		expect(asia.subtreeCount).toBe(7);
	});

	it('takes the root visibility from the caller', () => {
		expect(buildDomainTree(orgTree, { rootViewable: false })!.viewable).toBe(false);
	});

	it('leaves perimeters out', () => {
		const withPerimeter: OrgTreeFolder = {
			...orgTree,
			children: [folder('p', { content_type: 'PERIMETER' }), folder('d')]
		};
		expect(ids(buildDomainTree(withPerimeter, { rootViewable: true })!.children)).toEqual(['d']);
	});
});

describe('initiallyExpanded', () => {
	it('opens every parent of a small tree', () => {
		expect([...initiallyExpanded(tree())].sort()).toEqual(['asia', 'europe', 'france', 'global']);
	});

	it('opens only the root of a large tree', () => {
		expect([...initiallyExpanded(tree(), 3)]).toEqual(['global']);
	});
});

describe('visibleRows', () => {
	it('shows the children of expanded nodes only', () => {
		expect(ids(visibleRows(tree(), new Set(['global'])))).toEqual([
			'global',
			'asia',
			'europe',
			'vendors'
		]);
		expect(ids(visibleRows(tree(), new Set(['global', 'europe'])))).toEqual([
			'global',
			'asia',
			'europe',
			'france',
			'germany',
			'vendors'
		]);
	});

	it('shows the root alone when everything is collapsed', () => {
		expect(ids(visibleRows(tree(), new Set()))).toEqual(['global']);
	});
});

describe('searchDomainTree', () => {
	const textOf = (node: { name: string }) => node.name;

	it('is null for a blank query', () => {
		expect(searchDomainTree(tree(), '  ', textOf)).toBeNull();
	});

	it('shows a match with the path to it, whatever is collapsed', () => {
		const search = searchDomainTree(tree(), 'PARIS', textOf)!;
		expect([...search.matches]).toEqual(['paris']);
		expect(ids(visibleRows(tree(), new Set(), search))).toEqual([
			'global',
			'europe',
			'france',
			'paris'
		]);
	});

	it('requires every word of the query', () => {
		const search = searchDomainTree(tree(), 'fra nce', (node) => `${node.name} ${node.id}`)!;
		expect([...search.matches]).toEqual(['france']);
	});

	it('shows nothing when nothing matches', () => {
		const search = searchDomainTree(tree(), 'nowhere', textOf)!;
		expect(visibleRows(tree(), new Set(['global']), search)).toEqual([]);
	});
});
