<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import type { EmptyWidget } from '../types';
	import WidgetHeader from './WidgetHeader.svelte';

	let { widget }: { widget: EmptyWidget } = $props();
</script>

<div
	class="mt-2 w-80 max-w-full overflow-hidden rounded-xl border border-surface-200-800 bg-surface-50-950 shadow-sm"
	data-testid="chat-widget-empty"
>
	<WidgetHeader {widget} icon="fa-solid fa-table-list" />
	<div class="border-t border-surface-200-800 px-3 py-2.5 text-xs text-surface-600-400">
		{m.noResultFound()}
	</div>
</div>
