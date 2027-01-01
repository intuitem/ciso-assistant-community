import { flip as svelteFlip } from 'svelte/animate';
import { prefersReducedMotion } from 'svelte/motion';
import {
	fade as svelteFade,
	fly as svelteFly,
	scale as svelteScale,
	slide as svelteSlide,
	type TransitionConfig
} from 'svelte/transition';
import { isRtl } from '#lib/utils/direction.js';

// Svelte transitions run from JS, so the CSS reduced-motion guard in app.css can't reach them.
function still<P>(params: P): P {
	return prefersReducedMotion.current ? { ...params, delay: 0, duration: 0 } : params;
}

export const fade: typeof svelteFade = (node, params) => svelteFade(node, still(params));
// A positive `x` comes from the end of the line: the left in RTL.
export const fly: typeof svelteFly = (node, params) =>
	svelteFly(
		node,
		still(typeof params?.x === 'number' && isRtl() ? { ...params, x: -params.x } : params)
	);
export const scale: typeof svelteScale = (node, params) => svelteScale(node, still(params));
export const slide: typeof svelteSlide = (node, params) => svelteSlide(node, still(params));
export const flip: typeof svelteFlip = (node, fromTo, params) =>
	svelteFlip(node, fromTo, still(params));

// Transitions ---
export function dynamicTransition<T extends Transition>(
	node: Element,
	dynParams: DynamicTransitionParams<T>
): TransitionConfig {
	const { transition, params, enabled } = dynParams;

	if (enabled && !prefersReducedMotion.current) return transition(node, params);

	// it's better to just set the `duration` to 0 to prevent flickering
	if ('duration' in params) return transition(node, { duration: 0 });

	// if the transition doesn't provide a `duration` prop, then we'll just return this as a last resort
	return { duration: 0 };
}

type DynamicTransitionParams<T extends Transition> = {
	transition: T;
	params: TransitionParams<T>;
	enabled: boolean;
};

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Transition = (node: Element, params?: any) => TransitionConfig;
export type TransitionParams<T extends Transition> = Parameters<T>[1];
