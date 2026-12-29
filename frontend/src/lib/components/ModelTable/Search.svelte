<script lang="ts">
	import type { DataHandler } from '@vincjo/datatables/remote';
	import { m } from '#paraglide/messages.js';
	interface Props {
		handler: DataHandler;
		value?: string;
	}

	let { handler, value = $bindable('') }: Props = $props();

	let timeout: any;

	const search = () => {
		handler.search(value);
		clearTimeout(timeout);
		timeout = setTimeout(() => {
			handler.invalidate();
		}, 400);
	};
</script>

<input
	class="input bg-surface-50-950 flex-1 min-w-48 max-w-2xl compact:h-11"
	placeholder={m.searchPlaceholder()}
	data-testid="search-input"
	id="search-input"
	type="search"
	bind:value
	oninput={search}
/>
