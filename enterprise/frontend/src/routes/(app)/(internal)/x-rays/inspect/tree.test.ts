import { describe, expect, it } from 'vitest';
import {
	applyDraftToTree,
	filterShown,
	flattenTree,
	isDeletableLeaf,
	pruneDraft,
	type OrgTreeNode
} from './tree';

// root -> hidden -> x, root -> b
const orgTree = (writable: string[]): OrgTreeNode => {
	const node = (uuid: string, name: string, extra: Partial<OrgTreeNode> = {}): OrgTreeNode => ({
		uuid,
		name,
		content_type: 'DO',
		viewable: true,
		writable: writable.includes(uuid),
		...extra
	});
	return node('root', 'Global', {
		content_type: 'GL',
		children: [
			node('hidden', 'Hidden', { viewable: false, children: [node('x', 'X')] }),
			node('b', 'B', { content_count: 0 })
		]
	});
};

describe('flattenTree', () => {
	it('offers nothing on a domain the user cannot view', () => {
		const all = orgTree(['root', 'hidden', 'x', 'b']);
		const { byId } = flattenTree(all, all);
		expect(byId.get('hidden')).toMatchObject({
			name: 'Hidden',
			viewable: false,
			movable: false,
			canReceive: false
		});
		expect(byId.get('x')).toMatchObject({ name: 'X', movable: true, canReceive: true });
	});

	it('leaves a reader with nothing to change', () => {
		const { byId } = flattenTree(orgTree([]), orgTree([]));
		expect([...byId.values()].some((n) => n.movable || n.canReceive)).toBe(false);
	});
});

describe('pruneDraft', () => {
	const all = orgTree(['root', 'hidden', 'x', 'b']);
	const tree = flattenTree(all, all);
	const draft = (moves: Record<string, string>, baseline: Record<string, string | null>) => ({
		moves,
		baseline,
		deletes: []
	});

	it('keeps a move that still holds', () => {
		const kept = draft({ x: 'b' }, { x: 'hidden' });
		expect(pruneDraft(tree, kept, () => true)).toEqual(kept);
	});

	it('drops a move whose domain was moved by someone else since', () => {
		expect(pruneDraft(tree, draft({ x: 'b' }, { x: 'root' }), () => true).moves).toEqual({});
	});

	it('drops a move the user may no longer make', () => {
		const readOnly = flattenTree(orgTree([]), orgTree([]));
		expect(pruneDraft(readOnly, draft({ x: 'b' }, { x: 'hidden' }), () => true).moves).toEqual({});
	});

	it('drops deletions of domains that are gone', () => {
		expect(
			pruneDraft(tree, { moves: {}, baseline: {}, deletes: ['b', 'gone'] }, () => true).deletes
		).toEqual(['b']);
	});
});

it('drops what only held together with a move that no longer does', () => {
	// root -> a -> x, root -> b; x may not be moved any more
	const node = (uuid: string, children: OrgTreeNode[] = []): OrgTreeNode => ({
		uuid,
		name: uuid,
		content_type: uuid === 'root' ? 'GL' : 'DO',
		writable: uuid !== 'x',
		children
	});
	const live = node('root', [node('a', [node('x')]), node('b')]);
	const receiving = JSON.parse(JSON.stringify(live));
	receiving.children[0].children[0].writable = true;
	const tree = flattenTree(live, receiving);
	const stale = { moves: { x: 'b' }, baseline: { x: 'a' } };

	// Deleting `a` needed x out of it.
	expect(pruneDraft(tree, { ...stale, deletes: ['a', 'b'] }, () => true).deletes).toEqual(['b']);
	expect(pruneDraft(tree, { ...stale, deletes: ['b'] }, () => false).deletes).toEqual([]);
	// So did placing `a` under x: alone, it is a cycle.
	const cyclic = { moves: { x: 'b', a: 'x' }, baseline: { x: 'a', a: 'root' }, deletes: [] };
	expect(pruneDraft(tree, cyclic, () => true).moves).toEqual({});
});

it('never offers to delete a domain the user cannot view', () => {
	const tree = flattenTree(orgTree([]), orgTree([]));
	tree.childrenOf.set('hidden', []);
	expect(isDeletableLeaf(tree, 'hidden')).toBe(false);
	expect(isDeletableLeaf(tree, 'b')).toBe(true);
});

it('keeps perimeters and workspaces fixed, and a domain holding a hidden one undeletable', () => {
	const tree: OrgTreeNode = {
		uuid: 'root',
		name: 'Global',
		content_type: 'GL',
		children: [
			{
				uuid: 'a',
				name: 'A',
				content_type: 'DO',
				children: [
					{ uuid: 'per', name: 'per', content_type: 'PERIMETER' },
					{ uuid: 'en', name: 'en', content_type: 'EN' }
				]
			}
		]
	};
	const all = flattenTree(tree, tree);
	for (const id of ['per', 'en']) {
		expect(all.byId.get(id)).toMatchObject({ movable: false, canReceive: false });
	}
	const domainsOnly = filterShown(all, { perimeters: false, enclaves: false });
	expect([...domainsOnly.byId.keys()]).toEqual(['root', 'a']);
	expect(domainsOnly.byId.get('a')).toMatchObject({ childCount: 0, descendantCount: 0 });
	expect(isDeletableLeaf(all, 'a')).toBe(false);
});

it('keeps showing a domain staged out of a workspace once workspaces are hidden', () => {
	const node = (uuid: string, content_type: string, children: OrgTreeNode[] = []) => ({
		uuid,
		name: uuid,
		content_type,
		children
	});
	const org = node('root', 'GL', [node('en', 'EN', [node('x', 'DO')]), node('b', 'DO')]);
	const live = flattenTree(org, org);
	const stored = { moves: { x: 'b' }, baseline: { x: 'en' }, deletes: [] };
	expect(pruneDraft(live, stored, () => true)).toEqual(stored);
	const board = filterShown(applyDraftToTree(live, stored.moves), {
		perimeters: true,
		enclaves: false
	});
	expect([...board.byId.keys()]).toEqual(['root', 'b', 'x']);
	expect(board.byId.get('x')?.parentId).toBe('b');
});
