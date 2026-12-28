<script lang="ts">
	// A definition's Tracking tab: one row per domain measuring it, one column
	// per period, and in each cell the value recorded, whether it came in
	// time and whether it falls outside the metric's usual range.
	// Read only: a cell opens what is known about it, and the metric where
	// the value is recorded.
	import { m } from '#paraglide/messages.js';
	import { getLocale } from '#paraglide/runtime.js';
	import { formatMetricNumber, periodLabel } from '#lib/utils/metrics.js';
	import { safeTranslate } from '#lib/utils/i18n.js';

	type Cell = {
		state: 'recorded' | 'recorded_late' | 'late' | 'due' | 'open' | 'none';
		due?: string | null;
		sample?: string;
		value?: string;
		raw?: number | null;
		recorded_at?: string;
		observation?: string;
		source?: string;
		/** Set when the value falls outside the metric's usual range. */
		jump?: { low: number; high: number; direction: 'up' | 'down' } | null;
		/** A value came, and the reader may not see it. */
		hidden?: boolean;
	};
	type Row = {
		/** Empty when the reader may see the metric but not its domain. */
		folder: { id?: string; name?: string };
		instance: {
			id: string;
			name: string;
			status: string;
			frequency: string | null;
			tracked: boolean;
			is_derived: boolean;
			grace_days: number;
			target: number | null;
			owners: string[];
			/** Nobody owns it, not even someone the reader cannot see. */
			unassigned: boolean;
		} | null;
		cells: Cell[];
	};
	type Period = {
		start: string;
		end: string;
		phase: 'closed' | 'collecting' | 'open';
		expected: number;
		recorded: number;
		recorded_late: number;
		late: number;
		due: number;
		jumps: number;
	};
	export type Collection = {
		frequency: string;
		frequencies: string[];
		now: string;
		periods: Period[];
		rows: Row[];
		summary: {
			tracked: number;
			/** Domains holding a metric, and those holding none. */
			deployed: number;
			not_deployed: number;
			on_time: number;
			decided: number;
			on_time_rate: number | null;
		};
	};

	interface Props {
		definition: any;
		collection: Collection;
		/** How many closed periods are shown, and the link that shows another count. */
		periodCount: number;
		hrefFor: (params: { periods?: number; frequency?: string }) => string;
	}
	let { definition, collection, periodCount, hrefFor }: Props = $props();

	const locale = getLocale();
	const frequency = $derived(collection.frequency);
	const periods = $derived(collection.periods);
	const rows = $derived(collection.rows);
	const collectingIndex = $derived(periods.findIndex((p) => p.phase === 'collecting'));
	const collecting = $derived(collectingIndex >= 0 ? periods[collectingIndex] : null);
	const jumpsToCheck = $derived(periods.reduce((total, p) => total + p.jumps, 0));
	const qualitative = $derived(definition?.category === 'qualitative');
	const unitSymbol = $derived(definition?.unit?.name === 'percentage' ? ' %' : '');
	const closedCount = $derived(periods.filter((p) => p.phase !== 'open').length);

	// A domain the reader cannot see goes by its metric's name.
	function domainName(row: Row): string {
		return row.folder.name ?? row.instance?.name ?? '';
	}
	function day(value: string | null | undefined, withYear = false): string {
		if (!value) return '';
		return new Date(value).toLocaleDateString(locale, {
			day: 'numeric',
			month: 'short',
			...(withYear ? { year: 'numeric' } : {}),
			timeZone: 'UTC'
		});
	}
	function moment(value: string | null | undefined): string {
		if (!value) return '';
		return new Date(value).toLocaleString(locale, {
			day: 'numeric',
			month: 'short',
			year: 'numeric',
			hour: '2-digit',
			minute: '2-digit'
		});
	}
	function label(period: Period): string {
		return periodLabel(new Date(period.start), frequency, locale);
	}
	// Column heads stay short: "May", "Q3 2026", "2026", or the day a week starts.
	function shortLabel(period: Period): string {
		const start = new Date(period.start);
		if (frequency === 'monthly') {
			return start.toLocaleDateString(locale, { month: 'short', timeZone: 'UTC' });
		}
		if (frequency === 'weekly' || frequency === 'daily') return day(period.start);
		return label(period);
	}
	function shown(cell: Cell): string {
		if (cell.raw !== null && cell.raw !== undefined && !qualitative) {
			return formatMetricNumber(cell.raw, definition);
		}
		return cell.value ?? '';
	}
	// The due date a column announces: the one most of its cells share.
	function columnDue(index: number): string | null {
		const counts = new Map<string, number>();
		for (const row of rows) {
			const due = row.cells[index]?.due;
			if (due) counts.set(due, (counts.get(due) ?? 0) + 1);
		}
		let best: string | null = null;
		for (const [due, count] of counts) {
			if (best === null || count > (counts.get(best) ?? 0)) best = due;
		}
		return best;
	}
	function daysLate(cell: Cell): number {
		if (!cell.due) return 0;
		return Math.max(
			0,
			Math.floor((Date.parse(collection.now) - Date.parse(cell.due)) / 86_400_000)
		);
	}
	// The value before this one in the row, whatever the gap.
	function before(row: Row, index: number): { cell: Cell; period: Period } | null {
		for (let i = index - 1; i >= 0; i--) {
			const cell = row.cells[i];
			if (cell?.raw !== null && cell?.raw !== undefined) return { cell, period: periods[i] };
		}
		return null;
	}
	// Levels have a rank, not a distance: no difference is shown for them.
	function delta(row: Row, index: number): string {
		if (qualitative) return '';
		const cell = row.cells[index];
		const previous = before(row, index);
		if (!previous || cell?.raw === null || cell?.raw === undefined) return '';
		const change = cell.raw - (previous.cell.raw as number);
		const text = formatMetricNumber(Math.abs(change), definition);
		return `${change < 0 ? '−' : '+'}${text} ${m.collectionVsPrevious({ period: shortLabel(previous.period) })}`;
	}

	// A level's target is its position: shown by name, as its values are.
	function targetText(target: number): string {
		if (!qualitative) return `${formatMetricNumber(target, definition)}${unitSymbol}`;
		const name = definition?.choices_definition?.[target - 1]?.name;
		return name ? `[${target}] ${name}` : String(target);
	}

	function rowNote(row: Row): string {
		if (!row.instance) return m.collectionNotDeployed();
		const parts: string[] = [];
		if (row.instance.is_derived) parts.push(m.collectionComputed());
		else if (!row.instance.tracked) {
			parts.push(
				['active', 'stale'].includes(row.instance.status) && row.instance.frequency
					? m.collectionOtherFrequency({
							frequency: safeTranslate(row.instance.frequency).toLowerCase()
						})
					: m.collectionNotCollected()
			);
		}
		const recorded = collectingIndex >= 0 ? row.cells[collectingIndex]?.recorded_at : null;
		if (recorded) parts.push(m.collectionRecordedOn({ date: day(recorded) }));
		return parts.join(' · ');
	}

	// Kept as the metric and the period, not as a position: showing more
	// periods moves the columns, and the same value stays selected.
	let selected = $state<{ metric: string; period: string; frequency: string } | null>(null);
	const selection = $derived.by(() => {
		if (!selected || selected.frequency !== frequency) return null;
		const { metric, period: start } = selected;
		const row = rows.find((r) => r.instance?.id === metric);
		const index = periods.findIndex((p) => p.start === start);
		const cell = row?.cells[index];
		return row && cell ? { row, cell, period: periods[index], index } : null;
	});
	function isSelected(row: Row, column: number): boolean {
		return selection?.row === row && selection?.index === column;
	}
	function select(row: Row, column: number) {
		if (!row.instance) return;
		selected = isSelected(row, column)
			? null
			: { metric: row.instance.id, period: periods[column].start, frequency };
	}

	function cellClass(cell: Cell): string {
		if (cell.jump) {
			return 'bg-rose-50 dark:bg-rose-950/50 text-rose-700 dark:text-rose-400 font-semibold';
		}
		switch (cell.state) {
			case 'late':
				return 'bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-400 font-semibold';
			case 'due':
				return 'text-surface-500';
			case 'open':
				return 'text-surface-400';
			case 'none':
				return 'text-surface-300 collection-hatched';
			default:
				return 'text-surface-950-50';
		}
	}
</script>

<div class="flex flex-col gap-4" data-testid="collection-matrix">
	<div class="flex flex-wrap items-center gap-x-8 gap-y-3">
		<div class="flex flex-col">
			<span class="text-xs text-surface-500">{m.collectionDeployed()}</span>
			<span class="text-xl font-bold" data-testid="collection-deployed"
				>{collection.summary.deployed}
				<span class="text-sm font-medium text-surface-500"
					>{m.collectionOfDomains({
						count: collection.summary.deployed + collection.summary.not_deployed
					})}</span
				></span
			>
		</div>
		{#if collecting}
			<div class="flex flex-col">
				<span class="text-xs text-surface-500">{label(collecting)}</span>
				<span
					class="text-xl font-bold text-success-700 dark:text-success-400"
					data-testid="collection-on-time"
					>{collecting.recorded - collecting.recorded_late}
					<span class="text-sm font-medium text-surface-500">{m.collectionOnTime()}</span></span
				>
			</div>
			{#if collecting.recorded_late > 0}
				<div class="flex flex-col">
					<span class="text-xs text-surface-500">&nbsp;</span>
					<span class="text-xl font-bold text-amber-700 dark:text-amber-400"
						>{collecting.recorded_late}
						<span class="text-sm font-medium text-surface-500">{m.collectionRecordedLate()}</span
						></span
					>
				</div>
			{/if}
			<div class="flex flex-col">
				<span class="text-xs text-surface-500">&nbsp;</span>
				<span
					class="text-xl font-bold {collecting.late > 0
						? 'text-amber-700 dark:text-amber-400'
						: 'text-surface-400'}"
					data-testid="collection-late"
					>{collecting.late}
					<span class="text-sm font-medium text-surface-500">{m.collectionLate()}</span></span
				>
			</div>
		{/if}
		<div class="flex flex-col">
			<span class="text-xs text-surface-500">{m.collectionToCheck()}</span>
			<span
				class="text-xl font-bold {jumpsToCheck > 0
					? 'text-rose-700 dark:text-rose-400'
					: 'text-surface-400'}"
				data-testid="collection-jumps">{jumpsToCheck}</span
			>
		</div>
		{#if collection.summary.on_time_rate !== null}
			<div class="flex flex-col">
				<span class="text-xs text-surface-500"
					>{m.collectionOnTimeRate({ count: closedCount })}</span
				>
				<span class="text-xl font-bold" data-testid="collection-on-time-rate"
					>{Math.round(collection.summary.on_time_rate * 100)} %
					<span class="text-sm font-medium text-surface-500"
						>{collection.summary.on_time}/{collection.summary.decided}</span
					></span
				>
			</div>
		{/if}
		<span class="flex-1"></span>
		<div class="flex flex-wrap gap-2">
			{#if collection.frequencies.some((option) => option !== frequency)}
				{#each collection.frequencies as option}
					<a
						href={hrefFor({ frequency: option })}
						data-sveltekit-reset="false"
						class="chip {option === frequency
							? 'preset-filled-primary-500'
							: 'preset-outlined-surface-300-700'}">{safeTranslate(option)}</a
					>
				{/each}
				<span class="w-2"></span>
			{/if}
			{#each [6, 12] as count}
				<a
					href={hrefFor({ periods: count })}
					data-sveltekit-reset="false"
					class="chip {count === periodCount
						? 'preset-filled-primary-500'
						: 'preset-outlined-surface-300-700'}"
					data-testid="collection-periods-{count}">{m.collectionPeriodsChip({ count })}</a
				>
			{/each}
		</div>
	</div>

	{#if rows.length === 0}
		<p class="card bg-surface-50-950 p-6 text-surface-500">{m.collectionEmpty()}</p>
	{:else}
		<div class="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_20rem] gap-4 items-start">
			<div class="card bg-surface-50-950 shadow-sm border border-surface-200-800 overflow-hidden">
				<div class="overflow-x-auto">
					<table class="w-full border-collapse">
						<thead>
							<tr class="border-b border-surface-200-800">
								<th
									class="text-left text-xs font-semibold text-surface-500 px-3 py-2.5 min-w-[14rem] w-[26%]"
									>{m.domain()}</th
								>
								{#each periods as period, index}
									<th
										class="text-right text-xs font-semibold px-3 py-2.5 whitespace-nowrap
											{period.phase === 'collecting' ? 'text-primary-700 dark:text-primary-300' : 'text-surface-500'}"
										title={label(period)}
									>
										{shortLabel(period)}
										{#if period.phase === 'collecting' && columnDue(index)}
											<span class="font-medium"
												>· {m.collectionDue({ date: day(columnDue(index)) })}</span
											>
										{:else if period.phase === 'open'}
											<i
												class="fa-regular fa-hourglass-half ml-1 font-normal"
												title={m.collectionInProgress()}
												aria-label={m.collectionInProgress()}
											></i>
										{/if}
									</th>
								{/each}
							</tr>
						</thead>
						<tbody>
							{#each rows as row}
								<tr class="border-b border-surface-100-900" data-testid="collection-row">
									<td class="px-3 py-2.5 align-middle">
										{#if row.instance}
											<a
												href="/metric-instances/{row.instance.id}"
												class="font-semibold text-primary-700 dark:text-primary-300 hover:underline whitespace-nowrap"
												title={row.instance.name}>{domainName(row)}</a
											>
											<div class="text-xs text-surface-500">
												{#if row.instance.owners.length}
													{row.instance.owners.join(', ')}
												{:else if row.instance.tracked && row.instance.unassigned}
													<span class="text-amber-700 dark:text-amber-400 font-semibold"
														>{m.collectionNoOwner()}</span
													>
												{/if}
												{#if rowNote(row)}
													{#if row.instance.owners.length || (row.instance.tracked && row.instance.unassigned)}·{/if}
													{rowNote(row)}
												{/if}
											</div>
										{:else}
											<span class="font-semibold text-surface-500">{domainName(row)}</span>
											<div class="text-xs text-surface-500">{m.collectionNotDeployed()}</div>
										{/if}
									</td>
									{#if row.instance}
										{#each row.cells as cell, c}
											<td class="p-0 align-middle">
												<button
													type="button"
													class="block w-full h-12 px-3 text-right tabular-nums whitespace-nowrap {cellClass(
														cell
													)} {isSelected(row, c)
														? 'outline outline-2 -outline-offset-2 outline-primary-500 rounded-md'
														: ''}"
													aria-pressed={isSelected(row, c)}
													onclick={() => select(row, c)}
													data-testid="collection-cell"
													data-state={cell.state}
												>
													{#if cell.sample}
														{#if cell.state === 'recorded_late'}
															<i
																class="fa-regular fa-clock text-amber-600 dark:text-amber-400 text-xs mr-1"
																title={m.collectionLegendRecordedLate()}
																aria-hidden="true"
															></i>
														{/if}
														{shown(cell)}
														{#if cell.jump}
															<span aria-hidden="true"
																>{cell.jump.direction === 'up' ? '▲' : '▼'}</span
															>
														{/if}
													{:else if cell.hidden}
														<i
															class={cell.state === 'recorded_late'
																? 'fa-regular fa-clock text-amber-600 dark:text-amber-400'
																: 'fa-solid fa-check text-success-700 dark:text-success-400'}
															title={cell.state === 'recorded_late'
																? m.collectionLegendRecordedLate()
																: m.collectionRecorded()}
															aria-hidden="true"
														></i>
														<span class="sr-only"
															>{cell.state === 'recorded_late'
																? m.collectionLegendRecordedLate()
																: m.collectionRecorded()}</span
														>
													{:else if cell.state === 'late'}
														{m.collectionLate()}
													{:else if cell.state === 'due'}
														<span class="text-xs">{m.collectionDueShort()}</span>
													{:else}
														—
													{/if}
												</button>
											</td>
										{/each}
									{:else}
										<td colspan={periods.length} class="px-3 text-right text-sm text-surface-400"
											>—</td
										>
									{/if}
								</tr>
							{/each}
						</tbody>
						<tfoot>
							<tr class="bg-surface-100-900">
								<td class="px-3 py-2.5 text-sm font-semibold">{m.collectionRecordedRow()}</td>
								{#each periods as period}
									<td class="px-3 text-right text-sm tabular-nums whitespace-nowrap">
										{#if period.phase === 'open' || period.expected === 0}
											<span class="text-surface-400">—</span>
										{:else}
											<span
												class={period.recorded - period.recorded_late < period.expected
													? 'font-semibold text-amber-700 dark:text-amber-400'
													: 'font-semibold text-success-700 dark:text-success-400'}
												>{period.recorded - period.recorded_late}/{period.expected}</span
											>
										{/if}
									</td>
								{/each}
							</tr>
						</tfoot>
					</table>
				</div>
				<div
					class="px-3.5 py-2.5 border-t border-surface-200-800 flex flex-wrap gap-x-5 gap-y-1 text-xs text-surface-500"
				>
					<span class="inline-flex items-center gap-1.5"
						><span
							class="w-3.5 h-3.5 rounded-sm bg-amber-50 dark:bg-amber-950/50 border border-amber-200 dark:border-amber-800"
						></span>{m.collectionLegendLate()}</span
					>
					<span class="inline-flex items-center gap-1.5"
						><i class="fa-regular fa-clock text-amber-600 dark:text-amber-400" aria-hidden="true"
						></i>{m.collectionLegendRecordedLate()}</span
					>
					<span class="inline-flex items-center gap-1.5"
						><span
							class="w-3.5 h-3.5 rounded-sm bg-rose-50 dark:bg-rose-950/50 border border-rose-200 dark:border-rose-800"
						></span>{m.collectionLegendJump()}</span
					>
					<span class="inline-flex items-center gap-1.5"
						><span class="w-3.5 h-3.5 rounded-sm border border-surface-200-800 collection-hatched"
						></span>{m.collectionLegendNotExpected()}</span
					>
				</div>
			</div>

			<aside
				class="card bg-surface-50-950 shadow-sm border p-5 flex flex-col gap-3.5 {selection
					? 'border-primary-300'
					: 'border-surface-200-800'}"
				aria-label={m.collectionSelectedValue()}
				data-testid="collection-detail"
			>
				{#if selection}
					{@const cell = selection.cell}
					{@const row = selection.row}
					<div class="flex items-start justify-between gap-2">
						<div class="flex flex-col gap-0.5">
							<span class="text-xs text-surface-500"
								>{domainName(row)} · {label(selection.period)}</span
							>
							{#if cell.sample}
								<span
									class="text-2xl font-bold {cell.jump ? 'text-rose-700 dark:text-rose-400' : ''}"
									>{cell.value}</span
								>
							{:else if cell.hidden}
								<span class="text-2xl font-bold">{m.collectionRecorded()}</span>
							{:else if cell.state === 'late'}
								<span class="text-2xl font-bold text-amber-700 dark:text-amber-400"
									>{m.collectionLate()}</span
								>
							{:else}
								<span class="text-2xl font-bold text-surface-400">—</span>
							{/if}
						</div>
						{#if cell.sample && delta(row, selection.index)}
							<span
								class="text-xs font-semibold px-2 py-0.5 rounded-full whitespace-nowrap {cell.jump
									? 'bg-rose-50 dark:bg-rose-950/50 text-rose-700 dark:text-rose-400'
									: 'bg-surface-100-900 text-surface-600-400'}">{delta(row, selection.index)}</span
							>
						{/if}
					</div>

					{#if cell.jump}
						<p
							class="text-sm m-0 text-rose-700 dark:text-rose-400"
							data-testid="collection-usual-range"
						>
							{m.outsideUsualRange({
								low: formatMetricNumber(cell.jump.low, definition),
								high: `${formatMetricNumber(cell.jump.high, definition)}${unitSymbol}`
							})}
						</p>
					{/if}
					{#if cell.sample}
						<dl class="grid grid-cols-[5.5rem_minmax(0,1fr)] gap-x-3 gap-y-2 text-sm m-0">
							<dt class="text-surface-500">{m.collectionRecorded()}</dt>
							<dd class="m-0">
								{moment(cell.recorded_at)}
								{#if cell.due}
									<div
										class="text-xs {cell.state === 'recorded_late'
											? 'text-amber-700 dark:text-amber-400 font-semibold'
											: 'text-surface-500'}"
									>
										{cell.state === 'recorded_late'
											? m.collectionRecordedLateOn({ due: day(cell.due, true) })
											: m.collectionRecordedInTime({ due: day(cell.due, true) })}
									</div>
								{/if}
							</dd>
							{#if row.instance?.owners.length}
								<dt class="text-surface-500">{m.owner()}</dt>
								<dd class="m-0">{row.instance.owners.join(', ')}</dd>
							{/if}
							{#if cell.observation}
								<dt class="text-surface-500">{m.observation()}</dt>
								<dd class="m-0">{cell.observation}</dd>
							{/if}
							{#if row.instance?.target !== null && row.instance?.target !== undefined}
								<dt class="text-surface-500">{m.target()}</dt>
								<dd class="m-0">
									{targetText(row.instance.target)}
								</dd>
							{/if}
						</dl>
					{:else}
						<p class="text-sm m-0">
							{#if cell.hidden}
								{#if cell.due}
									{cell.state === 'recorded_late'
										? m.collectionRecordedLateOn({ due: day(cell.due, true) })
										: m.collectionRecordedInTime({ due: day(cell.due, true) })}.
								{/if}
								{m.collectionValueHidden()}
							{:else if cell.state === 'late'}
								{m.collectionNothingRecorded({ period: label(selection.period) })}.
								<span class="font-semibold text-amber-700 dark:text-amber-400"
									>{m.collectionLateBy({ date: day(cell.due, true), count: daysLate(cell) })}</span
								>
							{:else if cell.state === 'due'}
								{m.collectionWaiting({
									period: label(selection.period),
									date: day(cell.due, true)
								})}
							{:else if cell.state === 'open'}
								{m.collectionStillOpen({
									period: label(selection.period),
									date: day(cell.due, true)
								})}
							{:else}
								{m.collectionLegendNotExpected()}
							{/if}
						</p>
						{#if row.instance?.owners.length}
							<p class="text-sm m-0">
								<span class="text-surface-500">{m.owner()}</span>
								{row.instance.owners.join(', ')}
							</p>
						{/if}
					{/if}

					<div class="flex flex-col gap-2 mt-1">
						{#if cell.sample}
							<a
								href="/custom-metric-samples/{cell.sample}"
								class="btn preset-tonal-primary justify-center">{m.collectionOpenValue()}</a
							>
						{/if}
						{#if row.instance}
							<a
								href="/metric-instances/{row.instance.id}{cell.sample
									? ''
									: `?period=${selection.period.start.slice(0, 10)}`}"
								class="btn {cell.state === 'late'
									? 'preset-filled-primary-500'
									: 'preset-tonal-primary'} justify-center"
								data-testid="collection-open-metric"
								>{m.collectionOpenMetricIn({ domain: domainName(row) })}</a
							>
						{/if}
					</div>
				{:else}
					<p class="text-sm text-surface-500 m-0">{m.collectionSelectHint()}</p>
				{/if}
			</aside>
		</div>
	{/if}
</div>

<style>
	.collection-hatched {
		background: repeating-linear-gradient(
			135deg,
			rgb(128 128 128 / 0.1) 0 6px,
			transparent 6px 12px
		);
	}
</style>
