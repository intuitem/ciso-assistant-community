<script lang="ts">
	import {
		COLUMN_WIDTH,
		beginColumnResize,
		clampColumnWidth,
		resetColumnWidth,
		setColumnWidth,
		type ColumnWidthState
	} from '#lib/utils/column-resize.js';
	import { isRtl, logicalKey } from '#lib/utils/direction.js';
	import { m } from '#paraglide/messages.js';
	import { tick } from 'svelte';

	interface Props {
		/** Key of the column this handle resizes: its header cell carries it as data-column. */
		column: string;
		/** Name of the column, for the handle's label. */
		label: string;
		/** Widths of the table's columns; undefined while it keeps its automatic layout. */
		state: ColumnWidthState | undefined;
		/** Called as the widths change; `done` once the change is to be kept. */
		onChange: (state: ColumnWidthState | undefined, done: boolean) => void;
	}

	let { column, label, state: widths, onChange }: Props = $props();

	let resizing = $state(false);

	// Width of the column on screen, for assistive technology: a separator that
	// takes the focus must state its value, resized or not.
	let separator: HTMLElement | undefined = $state();
	let shownWidth = $state(0);
	$effect(() => {
		const cell = separator?.parentElement;
		if (!cell) return;
		const read = () => (shownWidth = Math.round(cell.getBoundingClientRect().width));
		read();
		if (typeof ResizeObserver === 'undefined') return;
		const observer = new ResizeObserver(read);
		observer.observe(cell);
		return () => observer.disconnect();
	});
	let hovered = $state(false);
	let focused = $state(false);
	// Where the guide is drawn, in the viewport: a line down the table from this
	// column's edge, while the handle is hovered, focused or dragged.
	let guide: { left: number; top: number; height: number } | null = $state(null);
	const active = $derived(resizing || hovered || focused);

	/** Put the guide on the column's edge as it is on screen now, or remove it. */
	function placeGuide(handle: HTMLElement) {
		const table = handle.closest('table');
		if (!active || !table) {
			guide = null;
			return;
		}
		const edge = handle.getBoundingClientRect();
		// Down to the end of the table, or of the box it scrolls in.
		const box = (table.parentElement ?? table).getBoundingClientRect();
		const bottom = Math.min(table.getBoundingClientRect().bottom, box.bottom);
		guide = {
			left: isRtl() ? edge.left - 1 : edge.right - 1,
			top: edge.top,
			height: Math.max(edge.height, bottom - edge.top)
		};
	}
	/** Once the table is laid out with its new widths. */
	const followGuide = (handle: HTMLElement) => tick().then(() => placeGuide(handle));
	const title = $derived(m.controlPlanResizeColumn({ column: label }));

	// Every column of the header row, as it is on screen now.
	function measure(handle: HTMLElement): Record<string, number> {
		const measured: Record<string, number> = {};
		for (const cell of handle.closest('tr')?.querySelectorAll<HTMLElement>('[data-column]') ?? []) {
			const key = cell.dataset.column;
			if (key) measured[key] = cell.getBoundingClientRect().width;
		}
		return measured;
	}

	/** The state a resize starts from, and the width the column starts at. */
	function begin(handle: HTMLElement) {
		const measured = measure(handle);
		const from = beginColumnResize(widths, measured);
		const own = from.widths[column] ?? COLUMN_WIDTH.fallback;
		// The last column may show wider than its own width: start from what is on screen.
		return { from, width: Math.max(own, Math.round(measured[column] ?? 0)) };
	}

	function start(event: PointerEvent) {
		if (event.button !== 0) return;
		const handle = event.currentTarget as HTMLElement;
		const startX = event.clientX;
		const { from, width: startWidth } = begin(handle);
		handle.setPointerCapture?.(event.pointerId);
		event.preventDefault();
		event.stopPropagation();
		resizing = true;
		placeGuide(handle);
		let latest = from;

		const move = (moveEvent: PointerEvent) => {
			latest = setColumnWidth(
				from,
				column,
				startWidth + (moveEvent.clientX - startX) * (isRtl() ? -1 : 1)
			);
			onChange(latest, false);
			followGuide(handle);
		};
		const stop = () => {
			handle.removeEventListener('pointermove', move);
			handle.removeEventListener('pointerup', stop);
			handle.removeEventListener('pointercancel', stop);
			resizing = false;
			// A press without a drag changes nothing, and keeps the automatic layout.
			if (latest !== from) onChange(latest, true);
			followGuide(handle);
		};
		handle.addEventListener('pointermove', move);
		handle.addEventListener('pointerup', stop);
		handle.addEventListener('pointercancel', stop);
	}

	function onkeydown(event: KeyboardEvent) {
		const step = { ArrowLeft: -COLUMN_WIDTH.step, ArrowRight: COLUMN_WIDTH.step }[
			logicalKey(event.key)
		];
		if (!step) return;
		event.preventDefault();
		event.stopPropagation();
		const handle = event.currentTarget as HTMLElement;
		const { from, width } = begin(handle);
		onChange(setColumnWidth(from, column, width + step), true);
		followGuide(handle);
	}
</script>

<!-- The handle of the Control Plan's columns: drag, double-click to reset, arrow keys. -->
<!-- Nothing shows at rest: hovered, focused or dragged, a line in the primary
     colour runs down the table from it. -->
<!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
<div
	bind:this={separator}
	role="separator"
	aria-orientation="vertical"
	aria-label={title}
	aria-valuemin={COLUMN_WIDTH.min}
	aria-valuemax={COLUMN_WIDTH.max}
	aria-valuenow={clampColumnWidth(shownWidth)}
	tabindex="0"
	data-testid="column-resizer-{column}"
	{title}
	class="absolute inset-y-0 right-0 z-10 w-2 cursor-col-resize touch-none focus:outline-none"
	onpointerdown={start}
	onpointerenter={(event) => {
		hovered = true;
		placeGuide(event.currentTarget);
	}}
	onpointerleave={(event) => {
		hovered = false;
		placeGuide(event.currentTarget);
	}}
	onfocus={(event) => {
		// A click focuses too: only the keyboard's focus shows the guide by itself.
		focused = event.currentTarget.matches(':focus-visible');
		placeGuide(event.currentTarget);
	}}
	onblur={(event) => {
		focused = false;
		placeGuide(event.currentTarget);
	}}
	onclick={(event) => event.stopPropagation()}
	ondblclick={(event) => {
		event.stopPropagation();
		onChange(resetColumnWidth(widths, column), true);
		followGuide(event.currentTarget);
	}}
	{onkeydown}
>
	{#if guide}
		<!-- Fixed, so that neither the header cell nor the scrolling box clips it. -->
		<div
			class="guide pointer-events-none fixed z-50 w-0.5 bg-primary-500"
			data-testid="column-resizer-guide"
			style:left="{guide.left}px"
			style:top="{guide.top}px"
			style:height="{guide.height}px"
		></div>
	{/if}
</div>

<style>
	/* A short wait, then a fade: a pointer that only crosses the header shows nothing. */
	.guide {
		animation: guide-in 120ms ease-out 120ms both;
	}
	@keyframes guide-in {
		from {
			opacity: 0;
		}
		to {
			opacity: 1;
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.guide {
			animation: none;
		}
	}
</style>
