import { afterEach, expect, it, vi } from 'vitest';
import type { BuilderStore } from './builder-state';
import { installKeyboardHandlers, setFocusedNode } from './keyboard';

const { isRtl } = vi.hoisted(() => ({ isRtl: { value: false } }));
vi.mock('#paraglide/runtime.js', () => ({
	getTextDirection: () => (isRtl.value ? 'rtl' : 'ltr')
}));

afterEach(() => setFocusedNode(null));

it.each([
	[false, 'ArrowRight', 'indentNode'],
	[false, 'ArrowLeft', 'outdentNode'],
	[true, 'ArrowLeft', 'indentNode'],
	[true, 'ArrowRight', 'outdentNode']
] as const)('rtl=%s: Alt+%s calls %s and never navigates', (rtl, code, method) => {
	isRtl.value = rtl;
	const builder = { indentNode: vi.fn(() => false), outdentNode: vi.fn(() => false) };
	const uninstall = installKeyboardHandlers(builder as unknown as BuilderStore);
	setFocusedNode({ nodeId: 'n', parent: null, siblingIndex: 0 });

	const event = new KeyboardEvent('keydown', { code, altKey: true, cancelable: true });
	window.dispatchEvent(event);
	uninstall();

	expect(builder[method]).toHaveBeenCalledOnce();
	expect(event.defaultPrevented).toBe(true);
});
