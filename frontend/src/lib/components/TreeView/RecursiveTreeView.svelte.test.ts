import { render, screen } from '@testing-library/svelte';
import { describe, expect, it } from 'vitest';
import RecursiveTreeView from './RecursiveTreeView.svelte';
import type { TreeViewNode } from './types';

const node = (
	id: string,
	contentProps: { assessable: boolean; hidden: boolean },
	children: TreeViewNode[] = []
): TreeViewNode => ({ id, content: id, contentProps, children });

const isHidden = (text: string) => screen.getByText(text).closest('.hidden') !== null;

describe('RecursiveTreeView', () => {
	it('keeps an assessable parent that matches while its children are hidden', () => {
		render(RecursiveTreeView, {
			nodes: [
				node('section', { assessable: false, hidden: false }, [
					node('parent', { assessable: true, hidden: false }, [
						node('child', { assessable: true, hidden: true })
					])
				])
			],
			expandedNodes: ['section', 'parent']
		});
		expect(isHidden('section')).toBe(false);
		expect(isHidden('parent')).toBe(false);
		expect(isHidden('child')).toBe(true);
	});

	it('hides a section whose requirements are all hidden', () => {
		render(RecursiveTreeView, {
			nodes: [
				node('section', { assessable: false, hidden: false }, [
					node('requirement', { assessable: true, hidden: true })
				])
			],
			expandedNodes: ['section']
		});
		expect(isHidden('section')).toBe(true);
	});
});
