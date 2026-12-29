<script lang="ts">
	import { getContext } from 'svelte';
	import { formatDateOrDateTime } from '#lib/utils/datetime.js';
	import { m } from '#paraglide/messages.js';
	import { getLocale } from '#paraglide/runtime.js';

	interface Props {
		meta: { eta: string | null; status: string };
		cell: string | null;
	}

	let { meta, cell }: Props = $props();

	const isLateForTarget =
		getContext<(control: { eta: string | null; status: string }) => boolean>('isLateForTarget');
</script>

{#if cell}
	<span class="inline-flex items-center gap-1 whitespace-nowrap">
		{formatDateOrDateTime(cell, getLocale())}
		{#if meta && isLateForTarget?.(meta)}
			<i
				class="fa-solid fa-triangle-exclamation text-warning-700 dark:text-warning-500"
				title={m.etaAfterTargetTreatmentDate()}
			></i>
		{/if}
	</span>
{:else}
	<span class="text-surface-400-600">--</span>
{/if}
