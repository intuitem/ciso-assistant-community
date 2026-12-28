<script lang="ts">
	import { m } from '#paraglide/messages.js';

	/**
	 * Small dismissible hint shown below md on pan/zoom visualisation pages that are not
	 * designed for phones.
	 */
	let dismissed = $state(false);
</script>

{#if !dismissed}
	<div
		class="hidden compact:flex mb-2 items-start gap-2 rounded-lg border border-surface-200-800 bg-surface-100-900 px-3 py-2 text-sm text-surface-700-300"
		role="note"
		data-testid="large-screen-hint"
	>
		<i class="fa-solid fa-desktop mt-0.5 shrink-0"></i>
		<span class="flex-1">{m.bestViewedOnLargerScreen()}</span>
		<button
			type="button"
			class="shrink-0 min-w-11 min-h-11 -my-2 -mr-2 flex items-center justify-center rounded-lg hover:bg-surface-200-800"
			aria-label={m.close()}
			onclick={() => (dismissed = true)}
		>
			<i class="fa-solid fa-xmark"></i>
		</button>
	</div>
{/if}
