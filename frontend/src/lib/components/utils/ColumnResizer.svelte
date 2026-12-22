<script lang="ts">
	import {
		COLUMN_WIDTH,
		beginColumnResize,
		resetColumnWidth,
		setColumnWidth,
		type ColumnWidthState
	} from '#lib/utils/column-resize.js';
	import { m } from '#paraglide/messages.js';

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
		let latest = from;

		const move = (moveEvent: PointerEvent) => {
			latest = setColumnWidth(from, column, startWidth + moveEvent.clientX - startX);
			onChange(latest, false);
		};
		const stop = () => {
			handle.removeEventListener('pointermove', move);
			handle.removeEventListener('pointerup', stop);
			handle.removeEventListener('pointercancel', stop);
			resizing = false;
			// A press without a drag changes nothing, and keeps the automatic layout.
			if (latest !== from) onChange(latest, true);
		};
		handle.addEventListener('pointermove', move);
		handle.addEventListener('pointerup', stop);
		handle.addEventListener('pointercancel', stop);
	}

	function onkeydown(event: KeyboardEvent) {
		const step = { ArrowLeft: -COLUMN_WIDTH.step, ArrowRight: COLUMN_WIDTH.step }[event.key];
		if (!step) return;
		event.preventDefault();
		event.stopPropagation();
		const { from, width } = begin(event.currentTarget as HTMLElement);
		onChange(setColumnWidth(from, column, width + step), true);
	}
</script>

<!-- The handle of the Control Plan's columns: drag, double-click to reset, arrow keys. -->
<!-- A faint line marks it at rest, so that the column shows it can be resized. -->
<!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
<div
	role="separator"
	aria-orientation="vertical"
	aria-label={title}
	aria-valuemin={COLUMN_WIDTH.min}
	aria-valuemax={COLUMN_WIDTH.max}
	aria-valuenow={widths?.widths[column]}
	tabindex="0"
	data-testid="column-resizer-{column}"
	{title}
	class="absolute inset-y-0 right-0 z-10 w-2 cursor-col-resize touch-none transition-colors hover:bg-violet-400/60 focus:outline-none focus-visible:bg-violet-400/60
		after:absolute after:inset-y-2 after:right-0 after:w-px after:bg-surface-300-700 after:content-[''] hover:after:hidden
		{resizing ? 'bg-violet-400/60' : ''}"
	onpointerdown={start}
	onclick={(event) => event.stopPropagation()}
	ondblclick={(event) => {
		event.stopPropagation();
		onChange(resetColumnWidth(widths, column), true);
	}}
	{onkeydown}
></div>
