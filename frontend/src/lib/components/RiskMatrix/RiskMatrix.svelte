<script lang="ts">
	import { Tooltip } from '@skeletonlabs/skeleton-svelte';
	import Cell from './Cell.svelte';
	import { buildRiskMatrix, reverseRows, transpose } from './utils';

	import { page } from '$app/state';
	import { isDark } from '#lib/utils/helpers.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import type { ComponentType } from 'svelte';
	import Legend from './Legend.svelte';
	import * as m from '#paraglide/messages.js';

	interface Props {
		// --- Props ---
		riskMatrix: any;
		wrapperClass?: string | undefined;
		matrixName: string; // used to differentiate bubbles tooltip names
		showLegend?: boolean;
		useBubbles?: boolean;
		data?: Array<Array<any>> | undefined; // Ensure data is typed correctly
		dataItemComponent?: ComponentType | undefined;
		// Axis configuration props
		swapAxes?: boolean; // Probability on X, Impact on Y if true
		flipVertical?: boolean; // Origin top-left for Y-axis if true
		labelStandard?: string;
	}

	let {
		riskMatrix,
		wrapperClass = '',
		matrixName,
		showLegend: showRisks = false,
		useBubbles = false,
		data = undefined,
		dataItemComponent = undefined,
		swapAxes = page.data.settings.risk_matrix_swap_axes ?? false,
		flipVertical = page.data.settings.risk_matrix_flip_vertical ?? false,
		labelStandard = page.data.settings.risk_matrix_labels ?? 'ISO'
	}: Props = $props();

	const parsedRiskMatrix = JSON.parse(riskMatrix.json_definition);
	const grid = parsedRiskMatrix.grid ?? [];
	const risk = parsedRiskMatrix.risk ?? [];
	const originalProbabilities = parsedRiskMatrix.probability ?? [];
	const originalImpacts = parsedRiskMatrix.impact ?? [];

	let finalMatrix: ReturnType<typeof buildRiskMatrix> = $state();
	let finalData: typeof data | undefined = $state();

	// Headers assignment remains the same
	let rawYAxisHeaders = $derived(swapAxes ? originalImpacts : originalProbabilities);
	let yAxisHeaders: typeof rawYAxisHeaders = $state([]);
	let xAxisHeaders = $derived(swapAxes ? originalProbabilities : originalImpacts);

	let yAxisType = $derived(swapAxes ? 'impact' : 'probability');
	let xAxisType = $derived(swapAxes ? 'probability' : 'impact');

	let yAxisLabel = $derived(safeTranslate(`${yAxisType}${labelStandard}`));
	let xAxisLabel = $derived(safeTranslate(`${xAxisType}${labelStandard}`));

	let baseMatrix = $derived(buildRiskMatrix(grid, risk));

	let baseData = $derived(
		data ? (data.some((row) => row && row.length > 0) ? data : undefined) : undefined
	);

	$effect(() => {
		yAxisHeaders = flipVertical ? rawYAxisHeaders.slice().reverse() : rawYAxisHeaders;

		let matrix = baseMatrix;
		let transformedData = baseData ? reverseRows(baseData) : undefined;

		if (swapAxes) {
			matrix = transpose(matrix);
			transformedData = transformedData && transpose(transformedData);
		}

		if (flipVertical) {
			matrix = reverseRows(matrix);
			transformedData = transformedData && reverseRows(transformedData);
		}

		finalMatrix = matrix;
		finalData = transformedData ?? [];
	});

	let classesCellText = $derived((backgroundHexColor: string | undefined | null): string => {
		if (!backgroundHexColor) return '';
		return isDark(backgroundHexColor) ? 'text-white' : 'text-black';
	});
</script>

<!-- should go Component? -->
{#snippet xAxisHeadersSnippet()}
	{#each xAxisHeaders as xHeader, j}
		<div
			class="flex flex-col items-center justify-center bg-surface-200-800 min-h-20 compact:min-h-14 compact:text-xs border-dotted border-black border-2 text-center p-1 {classesCellText(
				xHeader.hexcolor
			)}"
			style={xHeader.hexcolor ? `background: ${xHeader.hexcolor}` : ''}
			data-testid="x-axis-header-{j}"
		>
			<Tooltip openDelay={0} closeDelay={100}>
				<Tooltip.Trigger>
					<span
						class="font-semibold p-1 break-all compact:p-0 compact:text-[10px] compact:[overflow-wrap:anywhere] compact:[word-break:normal] {xAxisHeaders.length >
						3
							? 'compact:max-sm:inline-block compact:max-sm:max-h-24 compact:max-sm:rotate-180 compact:max-sm:[writing-mode:vertical-rl] compact:max-sm:[text-orientation:sideways]'
							: ''}"
						data-testid="x-header-name">{xHeader.name}</span
					>
					{#if xHeader.description}
						<i class="fa-solid fa-circle-info cursor-help *:pointer-events-none mt-1"></i>
					{/if}
				</Tooltip.Trigger>
				<Tooltip.Positioner class="!z-50">
					<Tooltip.Content>
						<div
							class="card bg-black p-4 shadow-lg rounded-sm w-max"
							style="color: {isDark(xHeader.hexcolor)
								? '#FFFFFF'
								: (xHeader.hexcolor ?? '#FFFFFF')}; max-width: min(28rem, 90vw);"
						>
							<p
								data-testid="x-header-description"
								class="font-semibold whitespace-pre-line break-words"
							>
								{xHeader.description}
							</p>
						</div>
					</Tooltip.Content>
				</Tooltip.Positioner>
			</Tooltip>
		</div>
	{/each}
{/snippet}

{#if grid.length === 0}
	<div
		class="flex items-center justify-center p-8 text-surface-600-400 italic"
		data-testid="risk-matrix-empty"
	>
		<i class="fa-solid fa-triangle-exclamation mr-2"></i>
		{m.riskMatrixEmpty()}
	</div>
{:else}
	<div class="flex flex-row items-center">
		<div
			class="flex font-semibold text-xl compact:text-sm -rotate-90 whitespace-nowrap mx-auto"
			data-testid="y-label"
		>
			{yAxisLabel}
		</div>

		<div class="flex flex-col w-full">
			{#if flipVertical}
				<div
					class="flex font-semibold text-xl compact:text-sm items-center justify-center p-2 mt-1"
					data-testid="x-label-flipped"
				>
					{xAxisLabel}
				</div>
			{/if}
			<div
				class="{wrapperClass} grid gap-1 w-full"
				style="grid-template-columns: auto repeat({xAxisHeaders.length}, minmax(0, 1fr)); grid-template-rows: repeat({yAxisHeaders.length}, minmax(0, 1fr)) auto;"
				data-testid="risk-matrix"
			>
				{#if flipVertical}
					<div></div>
					{@render xAxisHeadersSnippet()}
				{/if}
				{#each finalMatrix as row, i}
					{@const yHeader = yAxisHeaders[finalMatrix.length - 1 - i]}
					<div
						class="flex flex-col items-center min-h-20 compact:min-h-14 compact:text-[10px] compact:max-w-[4.5rem] compact:[overflow-wrap:anywhere] compact:p-0.5 justify-center bg-surface-200-800 border-dotted border-black border-2 text-center p-1 {classesCellText(
							yHeader.hexcolor
						)}"
						style={yHeader.hexcolor ? `background: ${yHeader.hexcolor}` : ''}
						data-testid="y-axis-header-{i}"
					>
						<Tooltip openDelay={0} closeDelay={100} positioning={{ placement: 'bottom-end' }}>
							<Tooltip.Trigger>
								<span class="font-semibold p-1 compact:p-0" data-testid="y-header-name"
									>{yHeader.name}</span
								>
								{#if yHeader.description}
									<i class="fa-solid fa-circle-info cursor-help *:pointer-events-none mt-1"></i>
								{/if}
							</Tooltip.Trigger>
							<Tooltip.Positioner class="!z-50">
								<Tooltip.Content>
									<div
										class="card bg-black p-4 shadow-lg rounded-sm w-max"
										style="color: {isDark(yHeader.hexcolor)
											? '#FFFFFF'
											: (yHeader.hexcolor ?? '#FFFFFF')}; max-width: min(28rem, 90vw);"
									>
										<p
											data-testid="y-header-description"
											class="font-semibold whitespace-pre-line break-words"
										>
											{yHeader.description}
										</p>
									</div>
								</Tooltip.Content>
							</Tooltip.Positioner>
						</Tooltip>
					</div>

					{#each row as cell, j}
						<Cell
							{cell}
							cellData={finalData ? finalData[i]?.[j] : undefined}
							{dataItemComponent}
							{useBubbles}
						/>
					{/each}
				{/each}

				{#if !flipVertical}
					<div></div>
					{@render xAxisHeadersSnippet()}
				{/if}
			</div>
			{#if !flipVertical}
				<div
					class="flex font-semibold text-xl compact:text-sm items-center justify-center p-2 mt-1"
					data-testid="x-label"
				>
					{xAxisLabel}
				</div>
			{/if}
		</div>
	</div>

	{#if showRisks}
		<Legend {parsedRiskMatrix} />
	{/if}
{/if}
