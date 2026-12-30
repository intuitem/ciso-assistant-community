import { render, waitFor } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import CalendarHeatmap from './CalendarHeatmap.svelte';

// The generated translations are tens of MB, and the chart needs a real canvas.
vi.mock('#paraglide/messages.js', () => ({ m: { activitiesCount: () => 'count' } }));
vi.mock('#paraglide/runtime.js', () => ({ getLocale: () => 'en' }));
vi.mock('echarts', () => ({}));
const mount = vi.hoisted(() => vi.fn());
const small = vi.hoisted(() => vi.fn(() => false));
vi.mock('#lib/utils/echartsTheme.js', () => ({
	mountThemeAwareChart: mount,
	isCompactViewport: small
}));

async function drawnOption(data?: Array<[string, number]>) {
	render(CalendarHeatmap, { props: { name: 'test', year: 2026, data } });
	await waitFor(() => expect(mount).toHaveBeenCalled());
	const getOption = mount.mock.calls[0][2];
	return getOption();
}

describe('CalendarHeatmap', () => {
	beforeEach(() => mount.mockReset());
	afterEach(() => {
		vi.useRealTimers();
		vi.unstubAllEnvs();
		document.documentElement.classList.remove('dark');
	});

	it.each([[[]], [undefined]])('draws no activity when there is none: %j', async (data) => {
		expect((await drawnOption(data)).series[0].data).toEqual([]);
	});

	it('draws the activity it is given', async () => {
		const option = await drawnOption([['2026-12-22', 3]]);
		expect(option.series[0].data).toEqual([['2026-12-22', 3]]);
	});

	it.each([
		['light', '#271D44'],
		['dark', '#D0BFDF']
	])(
		'makes the busiest days stand out in %s mode, without an upper bound',
		async (theme, color) => {
			document.documentElement.classList.toggle('dark', theme === 'dark');
			const { visualMap } = await drawnOption();
			expect(visualMap.pieces.at(-1)).toEqual({ gte: 9, color });
		}
	);

	it.each([
		['Europe/Paris', '2026-06-09T22:30:00Z'],
		['America/New_York', '2026-06-11T02:00:00Z']
	])('marks the local day as today in %s', async (timezone, now) => {
		vi.stubEnv('TZ', timezone);
		vi.useFakeTimers({ toFake: ['Date'], now: new Date(now) });
		const option = await drawnOption();
		expect(option.series[1].data).toEqual([['2026-06-10', 0]]);
	});

	it('shows the right day in the tooltip west of UTC', async () => {
		vi.stubEnv('TZ', 'America/New_York');
		const { tooltip } = await drawnOption();
		expect(tooltip.formatter({ value: ['2026-12-22', 3] })).toBe('12/22/2026<br/>count: 3');
	});

	it.each([
		[false, 12],
		[true, 6]
	])('leaves out every second month below md: %s', async (below, months) => {
		small.mockReturnValueOnce(below);
		const { calendar } = await drawnOption();
		expect(calendar.monthLabel.nameMap).toHaveLength(12);
		expect(calendar.monthLabel.nameMap.filter(Boolean)).toHaveLength(months);
	});

	it("does not let today's marker hide the count of the day", async () => {
		const option = await drawnOption();
		expect(option.series[1].silent).toBe(true);
	});
});
