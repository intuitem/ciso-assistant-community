<script lang="ts">
	import { reasonLabel, SITUATIONS, type ProjectRow } from '#lib/utils/projectSecurity.js';
	import { m } from '#paraglide/messages.js';

	interface Props {
		cell: ProjectRow['situation'];
		meta: ProjectRow;
	}

	let { cell, meta }: Props = $props();
</script>

{#if cell}
	{@const { label, icon, color } = SITUATIONS[cell]}
	<div class="font-medium whitespace-nowrap {color}">
		<i class="fa-solid {icon} mr-1.5"></i>{label()}
	</div>
	<div class="text-surface-600-400">{meta.reasons.map(reasonLabel).join(' · ')}</div>
{:else}
	<span class="text-surface-600-400">{m.projectNotCoveredByAccess()}</span>
{/if}
