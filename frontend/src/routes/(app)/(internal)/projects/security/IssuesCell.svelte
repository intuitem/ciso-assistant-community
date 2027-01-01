<script lang="ts">
	import { issueLabels, type ProjectRow } from '#lib/utils/projectSecurity.js';

	interface Props {
		cell: ProjectRow['issues'];
		meta: ProjectRow;
	}

	let { cell, meta }: Props = $props();
</script>

{#each meta.situation ? issueLabels(cell) : ['--'] as label (label)}
	<div class={cell.findings || cell.risks ? 'font-medium' : 'text-surface-600-400'}>{label}</div>
{/each}
