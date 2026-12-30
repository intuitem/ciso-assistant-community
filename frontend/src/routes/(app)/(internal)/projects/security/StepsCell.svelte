<script lang="ts">
	import { type ProjectRow } from '#lib/utils/projectSecurity.js';
	import Bar from './Bar.svelte';

	interface Props {
		cell: ProjectRow['progress'];
		[key: string]: any;
	}

	let { cell }: Props = $props();
</script>

{#if cell?.total}
	<Bar percent={(cell.done / cell.total) * 100} label="{cell.done}/{cell.total}" />
{:else}
	--
{/if}
