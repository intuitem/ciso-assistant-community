<script lang="ts">
	import type { Snippet } from 'svelte';

	let {
		onclose,
		width = 'max-w-md',
		children
	}: { onclose: () => void; width?: string; children: Snippet } = $props();

	const focusFirstField = (node: HTMLElement) => {
		const opener = document.activeElement as HTMLElement | null;
		(node.querySelector<HTMLElement>('input:not([type=hidden]), select, textarea') ?? node).focus();
		return { destroy: () => opener?.focus() };
	};
</script>

<svelte:window
	onkeydown={(e) => {
		if (e.key === 'Escape') onclose();
	}}
/>

<div
	class="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
	role="presentation"
	onclick={(e) => {
		if (e.target === e.currentTarget) onclose();
	}}
>
	<div
		use:focusFirstField
		role="dialog"
		aria-modal="true"
		tabindex="-1"
		class="w-full {width} rounded-2xl bg-surface-50-950 p-6 shadow-xl space-y-4 focus:outline-none"
	>
		{@render children()}
	</div>
</div>
