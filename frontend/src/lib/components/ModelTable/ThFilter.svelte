<script lang="ts">
	import type { DataHandler } from '@vincjo/datatables/remote';
	interface Props {
		handler: DataHandler;
		filterBy?: string;
		value?: string;
	}

	let { handler, filterBy = '', value = $bindable() }: Props = $props();
	let classProp = ''; // Replacing $$props.class
</script>

<th class="{classProp} py-0! compact:min-w-32 compact:flex-1 compact:px-0!">
	<input
		type="text"
		class="input placeholder:text-xs bg-transparent p-0 compact:h-11 compact:px-3"
		placeholder="Filter {filterBy}..."
		aria-label="Filter by {filterBy}"
		role="searchbox"
		bind:value
		oninput={() => {
			const debounceTimeout = setTimeout(() => {
				handler.filter(value ?? '', filterBy);
				handler.invalidate();
			}, 300);
			return () => clearTimeout(debounceTimeout);
		}}
	/>
</th>
