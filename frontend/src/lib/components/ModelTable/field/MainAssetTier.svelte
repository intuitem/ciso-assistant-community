<script lang="ts">
	import TierBadge from './TierBadge.svelte';

	interface Props {
		cell: { str?: string; security_tier?: { name: string; hexcolor: string } | null } | null;
		[key: string]: any;
	}

	let { cell }: Props = $props();
</script>

<TierBadge cell={cell?.security_tier} title={cell?.str} />
