import { describe, expect, it } from 'vitest';
import { toLogicalCss } from './logical-css';

describe('toLogicalCss', () => {
	it.each([
		['.a{margin-left:1px;padding-right:2px}', '.a{margin-inline-start:1px;padding-inline-end:2px}'],
		['.a { border-left-width: 1px; }', '.a { border-inline-start-width: 1px; }'],
		['.a{border-top-left-radius:1px}', '.a{border-start-start-radius:1px}'],
		['.a{border-bottom-right-radius:1px}', '.a{border-end-end-radius:1px}'],
		['.a{left:0;right:auto}', '.a{inset-inline-start:0;inset-inline-end:auto}'],
		['.a{text-align:left}', '.a{text-align:start}']
	])('%s', (css, expected) => {
		expect(toLogicalCss(css)).toBe(expected);
	});

	it.each([
		'.a{left:50%}',
		'.left-1\\/2{left:calc(1 / 2 * 100%)}',
		'.a{transition:margin-left 1s;transform-origin:left}',
		'.a{background-position:left;--left:1px}'
	])('leaves %s alone', (css) => {
		expect(toLogicalCss(css)).toBe(css);
	});
});
