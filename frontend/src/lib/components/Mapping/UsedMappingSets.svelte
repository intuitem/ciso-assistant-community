<script lang="ts">
	import MarkdownRenderer from '#lib/components/MarkdownRenderer.svelte';
	import * as m from '#paraglide/messages.js';

	interface UsedMappingSet {
		id: string;
		name: string;
		description: string | null;
	}

	interface Props {
		mappingSets?: UsedMappingSet[];
		class?: string;
	}

	let { mappingSets = [], class: className = '' }: Props = $props();
</script>

{#if mappingSets.length}
	<div class="space-y-4 text-sm {className}" data-testid="used-mapping-sets">
		{#each mappingSets as mappingSet, hop (hop)}
			<div>
				<span class="font-medium">{m.mapping()}:</span>
				<a
					class="anchor"
					href="/requirement-mapping-sets/{mappingSet.id}"
					target="_blank"
					rel="noopener noreferrer">{mappingSet.name}</a
				>
				{#if mappingSet.description}
					<MarkdownRenderer content={mappingSet.description} />
				{/if}
			</div>
		{/each}
	</div>
{/if}
