<script lang="ts">
	import { safeTranslate } from '#lib/utils/i18n.js';
	import type { FormGuide } from '#lib/utils/quickForms.js';
	import { m } from '#paraglide/messages.js';

	interface Props {
		cell: FormGuide | null | undefined;
		[key: string]: any;
	}

	let { cell }: Props = $props();
</script>

{#if cell?.effects.length}
	<ul>
		{#each cell.effects as effect (effect.text)}
			<li>{safeTranslate(effect.label)}</li>
		{/each}
	</ul>
{:else}
	<span class="text-surface-600-400">{m.formEffectsNone()}</span>
{/if}
