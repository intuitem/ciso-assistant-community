<script lang="ts">
	import type { Snippet } from 'svelte';

	let {
		onclose,
		width = 'max-w-md',
		children
	}: { onclose: () => void; width?: string; children: Snippet } = $props();

	const openModal = (dialog: HTMLDialogElement) => {
		const opener = document.activeElement as HTMLElement | null;
		dialog.showModal();
		dialog.querySelector<HTMLElement>('input:not([type=hidden]), select, textarea')?.focus();
		return {
			destroy: () => {
				dialog.close();
				opener?.focus();
			}
		};
	};
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<dialog
	use:openModal
	oncancel={(e) => {
		e.preventDefault();
		onclose();
	}}
	onclick={(e) => {
		if (e.target === e.currentTarget) onclose();
	}}
	class="m-auto w-[calc(100%-2rem)] {width} overflow-visible rounded-2xl bg-surface-50-950 text-inherit shadow-xl backdrop:bg-black/40"
>
	<div class="space-y-4 p-6">
		{@render children()}
	</div>
</dialog>
