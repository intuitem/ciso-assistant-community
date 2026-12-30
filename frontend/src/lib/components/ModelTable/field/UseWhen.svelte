<script lang="ts">
	import MarkdownDescription from './MarkdownDescription.svelte';

	interface Props {
		cell: string;
		meta: { description?: string | null };
	}

	let { cell, meta }: Props = $props();
</script>

{#if cell}
	{cell}
{:else}
	<MarkdownDescription cell={meta?.description ?? ''} />
{/if}
