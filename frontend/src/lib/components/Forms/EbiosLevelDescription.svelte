<script lang="ts">
	import { safeTranslate } from '#lib/utils/i18n.js';

	interface Props {
		criterion: 'dependency' | 'penetration' | 'maturity' | 'trust';
		level: number;
	}

	let { criterion, level }: Props = $props();
</script>

<!-- The EBIOS RM scale starts at 1: level 0 has no official meaning. -->
<p class="mt-1 text-xs text-surface-600-400" aria-live="polite">
	{#if level >= 1}{level}: {safeTranslate(`${criterion}Level${level}`)}{/if}
</p>
