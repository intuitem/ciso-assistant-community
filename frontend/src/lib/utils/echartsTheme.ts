import { browser } from '$app/env';
import { BELOW_MD } from '#lib/utils/viewport.js';

export function isDarkTheme(): boolean {
	return browser && document.documentElement.classList.contains('dark');
}

interface ThemeAwareChartOptions {
	rendererOpts?: Record<string, any>;
	/** Called after every (re)init so the component can attach instance-level
	 *  listeners (e.g. chart.on('click', …)) that don't survive a dispose. */
	onChart?: (chart: any) => void;
	/** Set false when the caller installs its own resize handling (e.g. a debounced
	 *  one for an expensive layout) and does not want the built-in listener too. */
	manageResize?: boolean;
	/** Below md (768px) the option is tightened: legend moves to a scrollable bottom row and
	 *  overlapping labels are hidden. Desktop options are never touched. Set false to opt out. */
	compact?: boolean;
}

export const isCompactViewport = (): boolean =>
	typeof window !== 'undefined' &&
	typeof window.matchMedia === 'function' &&
	window.matchMedia(BELOW_MD).matches;

/** Tweaks for a small screen, applied on a copy of the option; the caller's option is not mutated. */
function compactOption(option: any): any {
	const out = { ...option };
	const tweakLegend = (legend: any) =>
		legend && legend.show !== false
			? {
					itemWidth: 14,
					itemGap: 8,
					...legend,
					type: 'scroll',
					orient: 'horizontal',
					left: 'center',
					top: 'auto',
					bottom: 0,
					textStyle: { ...(legend.textStyle ?? {}), fontSize: 11 }
				}
			: legend;
	if (Array.isArray(out.legend)) out.legend = out.legend.map(tweakLegend);
	else if (out.legend) out.legend = tweakLegend(out.legend);
	if (out.legend && out.grid && !Array.isArray(out.grid)) {
		const b = out.grid.bottom;
		// A centred axis name sits below the tick labels: leave room for it above the legend row.
		const named = [out.xAxis]
			.flat()
			.some((axis: any) => axis?.name && ['middle', 'center'].includes(axis.nameLocation));
		const min = named ? 80 : 48;
		out.grid = { ...out.grid, bottom: typeof b === 'number' ? Math.max(b, min) : min };
	}
	const tweakAxis = (axis: any) =>
		axis && axis.type !== 'value'
			? { ...axis, axisLabel: { hideOverlap: true, ...(axis.axisLabel ?? {}) } }
			: axis;
	for (const key of ['xAxis', 'yAxis']) {
		if (Array.isArray(out[key])) out[key] = out[key].map(tweakAxis);
		else if (out[key]) out[key] = tweakAxis(out[key]);
	}
	if (Array.isArray(out.series))
		out.series = out.series.map((se: any) =>
			se?.type === 'pie'
				? { ...se, labelLayout: { hideOverlap: true, ...(se.labelLayout ?? {}) } }
				: se
		);
	return out;
}

/**
 * Inits an ECharts instance that rebuilds itself whenever the `dark` class on
 * <html> flips. `buildOption` is re-invoked on each theme change, so inline
 * theme-conditional colors are recomputed instead of frozen at first paint.
 * Returns a dispose function.
 */
export function mountThemeAwareChart(
	echarts: any,
	container: HTMLElement,
	buildOption: () => any,
	{
		rendererOpts = { renderer: 'svg' },
		onChart,
		manageResize = true,
		compact = true
	}: ThemeAwareChartOptions = {}
): () => void {
	let dark = isDarkTheme();
	let chart: any;
	let firstPaint = true;
	let builtWidth = 0;

	const init = () => {
		chart = echarts.init(container, dark ? 'dark' : null, rendererOpts);
		builtWidth = container.clientWidth;
		const built = buildOption();
		const option = {
			...(compact && isCompactViewport() ? compactOption(built) : built),
			backgroundColor: 'transparent'
		};
		// A theme-flip re-init must snap straight to the final frame: animating it looks
		// janky live, and window.print() can capture the chart mid-animation (blank/partial
		// in PDF exports). Only the very first mount keeps its entry animation.
		if (!firstPaint) {
			option.animation = false;
			// Treemap series have an animation default of their own, which wins over the chart's.
			if (option.series)
				option.series = [option.series].flat().map((se) => ({ ...se, animation: false }));
		}
		chart.setOption(option, true);
		onChart?.(chart);
		firstPaint = false;
	};
	init();
	container.setAttribute('data-theme-managed', 'true');

	let rebuild: ReturnType<typeof setTimeout> | undefined;
	const resize = () => {
		chart?.resize();
		// Compact options may size labels from the container: rebuild when a phone is rotated, once
		// the width has settled. A rebuild drops the zoom and the choices made in the legend.
		clearTimeout(rebuild);
		rebuild = setTimeout(() => {
			const width = container.clientWidth;
			if (!compact || !isCompactViewport() || !width || Math.abs(width - builtWidth) <= 1) return;
			chart.dispose();
			init();
		}, 200);
	};
	if (manageResize) window.addEventListener('resize', resize);

	// Containers resize without the window doing so (detail tables, accordions, tabs).
	// rAF-batched so a resize cannot loop.
	let pending = 0;
	const sizeObserver =
		!manageResize || typeof ResizeObserver === 'undefined'
			? undefined
			: new ResizeObserver(() => {
					cancelAnimationFrame(pending);
					pending = requestAnimationFrame(resize);
				});
	sizeObserver?.observe(container);

	const observer = new MutationObserver(() => {
		const now = isDarkTheme();
		if (now === dark) return;
		dark = now;
		chart.dispose();
		init();
	});
	observer.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });

	// Crossing the md breakpoint (rotation, split view) rebuilds so compact tweaks apply/lift.
	const mq =
		compact && typeof window.matchMedia === 'function' ? window.matchMedia(BELOW_MD) : undefined;
	const onBreakpoint = () => {
		chart.dispose();
		init();
	};
	mq?.addEventListener?.('change', onBreakpoint);

	return () => {
		observer.disconnect();
		mq?.removeEventListener?.('change', onBreakpoint);
		sizeObserver?.disconnect();
		cancelAnimationFrame(pending);
		clearTimeout(rebuild);
		if (manageResize) window.removeEventListener('resize', resize);
		container.removeAttribute('data-theme-managed');
		chart.dispose();
	};
}
