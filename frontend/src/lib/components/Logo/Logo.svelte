<script lang="ts">
	import ciso from '#lib/assets/ciso.svg';
	import EnterpriseLogo from '#enterprise/lib/components/Logo/Logo.svelte';
	import { IS_ENTERPRISE } from '#lib/utils/constants.js';

	interface Props {
		height?: number;
		width?: number;
	}

	let { height = 200, width = 200 }: Props = $props();
</script>

{#if IS_ENTERPRISE}
	<EnterpriseLogo {height} {width} />
{:else}
	<img class="c" {height} {width} src={ciso} alt="Ciso-assistant icon" data-testid="logo-image" />
{/if}
