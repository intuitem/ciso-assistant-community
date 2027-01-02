import type { Plugin } from 'vite';

const SIDE = { left: 'start', right: 'end' } as const;
const EDGE = { top: 'start', bottom: 'end' } as const;
type Side = keyof typeof SIDE;
type Edge = keyof typeof EDGE;

/** Rewrites left/right declarations to start/end, which the browser resolves from `dir`. */
export function toLogicalCss(css: string): string {
	return (
		css
			.replace(
				/(?<=[{;/\s])((?:scroll-)?(?:margin|padding)|border)-(left|right)(?=(?:-(?:width|style|color))?\s*:)/g,
				(_, property: string, side: Side) => `${property}-inline-${SIDE[side]}`
			)
			.replace(
				/(?<=[{;/\s])border-(top|bottom)-(left|right)-radius(?=\s*:)/g,
				(_, edge: Edge, side: Side) => `border-${EDGE[edge]}-${SIDE[side]}-radius`
			)
			// A 50% offset is one half of a translate(-50%) centring, which has no direction.
			.replace(
				/(?<=[{;/\s])(left|right)(?=\s*:(?!\s*(?:50%|calc\(\s*1\s*\/\s*2\s*\*\s*100%\s*\))))/g,
				(_, side: Side) => `inset-inline-${SIDE[side]}`
			)
			.replace(
				/(?<=[{;/\s])(text-align\s*:\s*)(left|right)\b/g,
				(_, property: string, side: Side) => property + SIDE[side]
			)
	);
}

/**
 * Lets `ml-2`, `left-0`, `text-left`... follow the page direction, in app.css and in component
 * styles. Wrap what must stay physical (charts, canvases, code) in `dir="ltr"`.
 */
export function logicalCss(): Plugin {
	return {
		name: 'logical-css',
		// After tailwindcss(), before Vite turns the CSS into a module.
		enforce: 'pre',
		transform: {
			filter: { id: { include: /\.css(?:$|\?)/, exclude: /node_modules/ } },
			handler: (css) => ({ code: toLogicalCss(css), map: null })
		}
	};
}
