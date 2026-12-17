<script lang="ts">
	import { donutValues, RESULT_BY_KEY } from '#lib/utils/portalResults.js';

	let { summary }: { summary: Record<string, any> } = $props();

	const values = $derived(donutValues(summary));
	// The bar matches the percentage, which leaves these out. The legend still counts them.
	const bar = $derived(
		values.filter((v) => v.itemStyle.color !== RESULT_BY_KEY.not_applicable.color)
	);
</script>

{#if bar.length}
	<div class="flex h-3 gap-0.5 overflow-hidden rounded-full" aria-hidden="true">
		{#each bar as v}
			<div style="flex: {v.value}; background-color: {v.itemStyle.color}"></div>
		{/each}
	</div>
{/if}
<ul class="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-sm text-surface-700-300">
	{#each values as v}
		<li class="flex items-center gap-1.5">
			<span class="h-2.5 w-2.5 shrink-0 rounded-sm" style="background-color: {v.itemStyle.color}"
			></span>
			{v.name} ({v.value})
		</li>
	{/each}
</ul>
