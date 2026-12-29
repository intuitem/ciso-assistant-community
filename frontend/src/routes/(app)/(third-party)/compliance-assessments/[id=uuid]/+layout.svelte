<script lang="ts">
	import { page } from '$app/state';
	let { children } = $props();
</script>

<!-- The audit pages read the audit's id and permissions once. Same-route navigation
     to another audit reuses the component, leaving the previous audit's filters and
     export links on screen: key the subtree on the id so it remounts instead. -->
{#key page.params.id}
	{@render children()}
{/key}
