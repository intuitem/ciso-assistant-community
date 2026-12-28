<script lang="ts">
	interface Props {
		data: any;
	}

	let { data }: Props = $props();
</script>

<p
	class="whitespace-nowrap compact:max-w-full compact:whitespace-normal compact:text-center compact:[overflow-wrap:anywhere]"
>
	{#if data.strength_of_knowledge && data.strength_of_knowledge.symbol !== undefined}
		<span class="font-mono text-lg">{data.strength_of_knowledge.symbol}</span>
	{/if}
	<span>{data.ref_id}</span>
</p>
