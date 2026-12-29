import { describe, expect, it } from 'vitest';
import type { TreeNode } from '../FocusMode/FolderTreeNode.svelte';
import { focusDefault, keepOnlyEnclaveOf } from './folder-tree';

function folder(uuid: string, content_type: string, children: TreeNode[] = []): TreeNode {
	return { name: uuid, uuid, content_type, writable: true, children };
}

const tree = folder('root', 'GL', [
	folder('domain', 'DO', [
		folder('vendor-a', 'EN', [folder('vendor-a-sub', 'DO')]),
		folder('vendor-b', 'EN')
	]),
	folder('vendor-c', 'EN')
]);

function uuids(node: TreeNode | null): string[] {
	if (!node) return [];
	return [node.uuid, ...(node.children ?? []).flatMap(uuids)];
}

describe('keepOnlyEnclaveOf', () => {
	it('drops every enclave when the value is not in one', () => {
		expect(uuids(keepOnlyEnclaveOf(tree, 'domain'))).toEqual(['root', 'domain']);
		expect(uuids(keepOnlyEnclaveOf(tree, null))).toEqual(['root', 'domain']);
	});

	it('keeps the enclave holding the value, and only that one', () => {
		expect(uuids(keepOnlyEnclaveOf(tree, 'vendor-b'))).toEqual(['root', 'domain', 'vendor-b']);
		expect(uuids(keepOnlyEnclaveOf(tree, 'vendor-a-sub'))).toEqual([
			'root',
			'domain',
			'vendor-a',
			'vendor-a-sub'
		]);
	});
});

describe('focusDefault', () => {
	const none: ReadonlySet<string> = new Set();
	const org = folder('root', 'GL', [
		folder('group', 'DO', [folder('subsidiary', 'DO', [folder('plant', 'DO')])]),
		{ ...folder('read-only', 'DO'), writable: false },
		folder('vendor', 'EN')
	]);

	it('proposes the focused domain, with its path below the root', () => {
		expect(focusDefault(org, 'plant', ['DO', 'GL'], none)).toEqual({
			id: 'plant',
			name: 'plant',
			path: ['group', 'subsidiary']
		});
		expect(focusDefault(org, 'group', ['DO', 'GL'], none)).toEqual({
			id: 'group',
			name: 'group',
			path: []
		});
	});

	it('proposes nothing without a focus, or for a focus outside the tree', () => {
		expect(focusDefault(org, null, ['DO', 'GL'], none)).toBeNull();
		expect(focusDefault(org, undefined, ['DO', 'GL'], none)).toBeNull();
		expect(focusDefault(org, 'elsewhere', ['DO', 'GL'], none)).toBeNull();
	});

	it('proposes nothing the user could not pick', () => {
		expect(focusDefault(org, 'read-only', ['DO', 'GL'], none)).toBeNull();
		expect(focusDefault(org, 'vendor', ['DO', 'GL'], none)).toBeNull();
	});

	it('proposes nothing in an excluded subtree', () => {
		expect(focusDefault(org, 'plant', ['DO', 'GL'], new Set(['plant']))).toBeNull();
		expect(focusDefault(org, 'plant', ['DO', 'GL'], new Set(['group']))).toBeNull();
	});
});
