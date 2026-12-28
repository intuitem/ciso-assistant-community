import { readable } from 'svelte/store';

/** Follows a media query. SSR-safe: false on the server. */
const matches = (query: string) =>
	readable(false, (set) => {
		if (typeof window === 'undefined' || !window.matchMedia) return;
		const mql = window.matchMedia(query);
		set(mql.matches);
		const handler = (e: MediaQueryListEvent) => set(e.matches);
		mql.addEventListener('change', handler);
		return () => mql.removeEventListener('change', handler);
	});

// In rem, like the breakpoints of Tailwind: with a larger font size in the browser, code and
// style sheet switch at the same width.

export const BELOW_MD = 'screen and (width < 48rem)';

/** Below the Tailwind `md` breakpoint (768px): the sidebar is a drawer over the page and the
 *  content uses its compact layout. */
export const isBelowMd = matches(BELOW_MD);
