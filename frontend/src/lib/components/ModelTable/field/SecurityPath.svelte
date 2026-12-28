<script lang="ts">
	import { m } from '#paraglide/messages.js';

	interface Props {
		cell: { done: number; total: number } | null | undefined;
		[key: string]: any;
	}

	let { cell }: Props = $props();
</script>

{#if cell}
	<span class="tabular-nums" title={m.securityPath()}>{cell.done}/{cell.total}</span>
{:else}
	--
{/if}
