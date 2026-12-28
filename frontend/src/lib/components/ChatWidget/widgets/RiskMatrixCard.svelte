<script lang="ts">
	import { page } from '$app/state';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import { isDark } from '#lib/utils/helpers.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { m } from '#paraglide/messages.js';
	import type { RiskMatrixWidget } from '../types';
	import { matrixLayout } from './matrix';
	import WidgetHeader from './WidgetHeader.svelte';

	type Scope = RiskMatrixWidget['scopes'][number];
	type Cell = Scope['cells'][number];

	let { widget }: { widget: RiskMatrixWidget } = $props();

	// the instance's own matrix conventions, as on the risk assessment pages
	const layout = $derived(matrixLayout(widget, page.data?.settings));

	let selectedScope = $state<string | null>(null);
	let selectedKey = $state<string | null>(null);

	const scope = $derived(
		widget.scopes.find((entry) => entry.scope === selectedScope) ??
			widget.scopes.find((entry) => entry.scope === 'current') ??
			widget.scopes[0]
	);

	const key = (probability: number, impact: number) => `${probability}:${impact}`;
	const levelOf = (cell: { probability: number; impact: number }) =>
		widget.grid[cell.probability]?.[cell.impact] ?? 0;

	const cells = $derived(
		new Map<string, Cell>(scope.cells.map((cell) => [key(cell.probability, cell.impact), cell]))
	);
	// opens on the worst populated cell: the scenarios one came to see
	const worst = $derived(
		scope.cells.reduce<Cell | null>(
			(best, cell) =>
				!best ||
				levelOf(cell) > levelOf(best) ||
				(levelOf(cell) === levelOf(best) && cell.count > best.count)
					? cell
					: best,
			null
		)
	);
	const selected = $derived((selectedKey && cells.get(selectedKey)) || worst);

	const rowNames = $derived(layout.rowNames);
	const colNames = $derived(layout.colNames);
	const rowOrder = $derived(layout.rowOrder);
	const position = (row: number, col: number) => layout.cellAt(row, col);

	const rowLabel = $derived(safeTranslate(`${layout.rowAxis}${layout.labelStandard}`));
	const colLabel = $derived(safeTranslate(`${layout.colAxis}${layout.labelStandard}`));

	// scenarios per level, highest first: the legend doubles as the tally
	const levelCounts = $derived(
		widget.levels
			.map((level, index) => ({
				...level,
				count: scope.cells
					.filter((cell) => levelOf(cell) === index)
					.reduce((sum, cell) => sum + cell.count, 0)
			}))
			.reverse()
	);
</script>

<div
	class="mt-2 w-[26rem] max-w-full overflow-hidden rounded-xl border border-surface-200-800 bg-surface-50-950 shadow-sm"
	data-testid="chat-widget-risk-matrix"
>
	<WidgetHeader
		{widget}
		icon="fa-solid fa-table-cells"
		count={widget.scenario_count}
		subtitle={widget.name}
	/>
	{#if widget.scopes.length > 1}
		<div class="flex gap-1 border-t border-surface-200-800 px-3 py-1.5" role="tablist">
			{#each widget.scopes as entry}
				{@const active = entry.scope === scope.scope}
				<button
					type="button"
					role="tab"
					aria-selected={active}
					onclick={() => {
						selectedScope = entry.scope;
						selectedKey = null;
					}}
					class="shrink-0 whitespace-nowrap rounded-md px-2 py-0.5 text-[11px] transition-colors
						{active
						? 'bg-violet-100 font-medium text-violet-700 dark:bg-violet-900 dark:text-violet-200'
						: 'text-surface-600-400 hover:bg-surface-100-900'}"
				>
					{safeTranslate(entry.scope)}
				</button>
			{/each}
		</div>
	{/if}

	<div class="border-t border-surface-200-800 px-3 py-2.5">
		<div class="mb-1 text-[9px] font-medium uppercase tracking-wide text-surface-500">
			{rowLabel}
		</div>
		<div
			class="grid gap-0.5"
			style="grid-template-columns: minmax(0, 4.5rem) repeat({colNames.length}, minmax(0, 1fr));"
			role="grid"
		>
			{#each rowOrder as row}
				<div
					class="flex items-center pr-1.5 text-[10px] leading-tight text-surface-600-400"
					title={rowNames[row]}
				>
					<span class="line-clamp-2">{rowNames[row]}</span>
				</div>
				{#each colNames as _, col}
					{@const at = position(row, col)}
					{@const cell = cells.get(key(at.probability, at.impact))}
					{@const level = widget.levels[levelOf(at)]}
					{@const active = !!cell && selected === cell}
					<button
						type="button"
						disabled={!cell}
						aria-pressed={active}
						title="{level?.name ?? ''}{cell ? `: ${cell.count}` : ''}"
						onclick={() => (selectedKey = key(at.probability, at.impact))}
						class="flex h-9 items-center justify-center rounded-sm text-sm font-semibold tabular-nums transition-shadow
							{cell ? 'cursor-pointer' : 'cursor-default opacity-35'}
							{active ? 'ring-2 ring-surface-950-50 ring-offset-1 ring-offset-surface-50-950' : ''}
							{isDark(level?.hexcolor) ? 'text-white' : 'text-black'}"
						style="background-color: {level?.hexcolor || 'transparent'}"
						data-testid="chat-widget-risk-matrix-cell"
					>
						{cell?.count ?? ''}
					</button>
				{/each}
			{/each}
			<div></div>
			{#each colNames as name}
				<div class="pt-0.5 text-center text-[10px] leading-tight text-surface-600-400" title={name}>
					<span class="line-clamp-2">{name}</span>
				</div>
			{/each}
		</div>
		<div class="mt-1 text-right text-[9px] font-medium uppercase tracking-wide text-surface-500">
			{colLabel}
		</div>

		<!-- the matrix colours are named here: a level is never colour alone -->
		<div class="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[10px] text-surface-600-400">
			{#each levelCounts as level}
				<span class="flex items-center gap-1">
					<span
						class="inline-block h-2.5 w-2.5 rounded-sm"
						style="background-color: {level.hexcolor || 'transparent'}"
					></span>
					{level.name}
					<span class="tabular-nums text-surface-800-200">{level.count}</span>
				</span>
			{/each}
			{#if scope.unrated > 0}
				<span>{m.chatWidgetNotRated({ count: scope.unrated })}</span>
			{/if}
		</div>
	</div>

	{#if selected}
		{@const level = widget.levels[levelOf(selected)]}
		<div
			class="border-t border-surface-200-800 px-3 py-2"
			data-testid="chat-widget-risk-matrix-cell-items"
		>
			<div class="flex items-center gap-1.5 text-[11px] text-surface-600-400">
				<span
					class="inline-block h-2.5 w-2.5 shrink-0 rounded-sm"
					style="background-color: {level?.hexcolor || 'transparent'}"
				></span>
				<span class="font-medium text-surface-800-200">{level?.name}</span>
				<span class="truncate">
					{widget.probability[selected.probability]} × {widget.impact[selected.impact]}
				</span>
			</div>
			<ul class="mt-1 space-y-0.5 text-xs">
				{#each selected.items as item (item.id)}
					<li class="truncate">
						{#if item.ref_id}
							<span class="mr-1 text-[10px] text-surface-500">{item.ref_id}</span>
						{/if}
						{#if item.url}
							<Anchor
								href={item.url}
								label={item.name}
								title={item.name}
								class="font-medium text-violet-600 hover:underline dark:text-violet-300"
							>
								{item.name}
							</Anchor>
						{:else}
							{item.name}
						{/if}
					</li>
				{/each}
				{#if selected.count > selected.items.length}
					<li class="text-[10px] text-surface-500">
						{m.chatWidgetMoreItems({ count: selected.count - selected.items.length })}
					</li>
				{/if}
			</ul>
		</div>
	{/if}
</div>
