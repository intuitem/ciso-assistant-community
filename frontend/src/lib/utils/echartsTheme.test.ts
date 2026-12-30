import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { mountThemeAwareChart } from './echartsTheme';

const chart = { setOption: vi.fn(), resize: vi.fn(), dispose: vi.fn() };
const echarts = { init: vi.fn(() => chart) };

let width = 1280;
let onBreakpoint: (() => void) | undefined;

const build = () => ({
	legend: { right: 0, orient: 'vertical' },
	grid: { bottom: 10 },
	xAxis: { type: 'category', name: 'Time', nameLocation: 'middle' },
	yAxis: { type: 'value' },
	series: [{ type: 'pie' }, { type: 'bar' }]
});
const drawn = () => chart.setOption.mock.lastCall![0];

describe('mountThemeAwareChart below md', () => {
	beforeEach(() => {
		vi.clearAllMocks();
		vi.stubGlobal('matchMedia', (query: string) => ({
			get matches() {
				return width < Number(/width < ([\d.]+)rem/.exec(query)?.[1]) * 16;
			},
			addEventListener: (_: string, listener: () => void) => (onBreakpoint = listener),
			removeEventListener: () => (onBreakpoint = undefined)
		}));
	});
	afterEach(() => vi.unstubAllGlobals());

	it('leaves the option alone on a large screen', () => {
		width = 768;
		const dispose = mountThemeAwareChart(echarts, document.createElement('div'), build);
		expect(drawn()).toEqual({ ...build(), backgroundColor: 'transparent' });
		dispose();
	});

	it('moves the legend under the chart and hides overlapping labels', () => {
		width = 767;
		const dispose = mountThemeAwareChart(echarts, document.createElement('div'), build);
		const option = drawn();
		expect(option.legend).toMatchObject({ type: 'scroll', orient: 'horizontal', bottom: 0 });
		expect(option.grid.bottom).toBe(80); // room for the axis name and the legend
		expect(option.xAxis.axisLabel).toEqual({ hideOverlap: true });
		expect(option.yAxis).toEqual({ type: 'value' });
		expect(option.series).toEqual([
			{ type: 'pie', labelLayout: { hideOverlap: true } },
			{ type: 'bar' }
		]);
		dispose();
	});

	it('can be opted out of', () => {
		width = 767;
		const dispose = mountThemeAwareChart(echarts, document.createElement('div'), build, {
			compact: false
		});
		expect(drawn()).toEqual({ ...build(), backgroundColor: 'transparent' });
		dispose();
	});

	it('draws a rebuilt chart without animation, whatever the default of its series', () => {
		width = 768;
		const treemap = () => ({ series: { type: 'treemap' } });
		const dispose = mountThemeAwareChart(echarts, document.createElement('div'), treemap);
		expect(drawn()).toEqual({ ...treemap(), backgroundColor: 'transparent' });
		onBreakpoint!();
		expect(drawn().animation).toBe(false);
		expect(drawn().series).toEqual([{ type: 'treemap', animation: false }]);
		dispose();
	});

	it('redraws once after the width has changed, until disposed', () => {
		vi.useFakeTimers();
		try {
			width = 700;
			const container = document.createElement('div');
			let containerWidth = 500;
			Object.defineProperty(container, 'clientWidth', { get: () => containerWidth });
			const dispose = mountThemeAwareChart(echarts, container, build);
			for (containerWidth of [450, 420, 400]) {
				window.dispatchEvent(new Event('resize'));
				vi.advanceTimersByTime(100);
			}
			expect(chart.resize).toHaveBeenCalledTimes(3);
			expect(echarts.init).toHaveBeenCalledTimes(1);
			vi.advanceTimersByTime(200);
			expect(echarts.init).toHaveBeenCalledTimes(2);

			containerWidth = 500;
			window.dispatchEvent(new Event('resize'));
			dispose();
			vi.advanceTimersByTime(200);
			expect(echarts.init).toHaveBeenCalledTimes(2);
		} finally {
			vi.useRealTimers();
		}
	});

	it('redraws when the screen crosses the breakpoint, until disposed', () => {
		width = 768;
		const dispose = mountThemeAwareChart(echarts, document.createElement('div'), build);
		width = 767;
		onBreakpoint!();
		expect(drawn().legend.bottom).toBe(0);
		expect(chart.dispose).toHaveBeenCalledTimes(1);
		dispose();
		expect(onBreakpoint).toBeUndefined();
	});
});
