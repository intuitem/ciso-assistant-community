<script lang="ts">
	interface Props {
		percent: number;
		label: string;
	}

	let { percent, label }: Props = $props();
</script>

<div class="flex items-center gap-2 whitespace-nowrap">
	<div class="h-1.5 w-16 rounded-full bg-surface-200-800 overflow-hidden" aria-hidden="true">
		<div class="h-full bg-primary-500" style="width: {percent}%"></div>
	</div>
	<span class="tabular-nums">{label}</span>
</div>
