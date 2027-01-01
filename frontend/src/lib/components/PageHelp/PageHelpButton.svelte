<script lang="ts">
	import { page } from '$app/state';
	import { m } from '#paraglide/messages.js';
	import { getPageHelp } from '#lib/utils/page-help.js';
	import { pageHelpOpen } from '#lib/utils/stores.js';

	const help = $derived(getPageHelp(page.url.pathname));
	const experience = $derived(page.data.user?.preferences?.ui?.experience);
	const open = $derived(help ? ($pageHelpOpen[help.key] ?? experience === 'new') : false);
</script>

{#if help && experience !== 'expert'}
	<button
		type="button"
		onclick={() => ($pageHelpOpen = { ...$pageHelpOpen, [help.key]: !open })}
		aria-label={m.aboutThisPage()}
		aria-expanded={open}
		data-testid="page-help-button"
		class="flex items-center gap-2 shrink-0 rounded-lg border border-surface-200-800 bg-surface-100-900/80 px-2 py-1 sm:px-3 sm:py-1.5
			text-xs text-surface-600-400 hover:bg-surface-200-800 hover:border-surface-300-700 hover:text-surface-700-300
			transition-all duration-150 cursor-pointer"
	>
		<i class="fa-solid fa-circle-question text-surface-500" aria-hidden="true"></i>
		<span class="hidden lg:inline">{m.aboutThisPage()}</span>
	</button>
{/if}
