<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';

	// A document's evidence is where the document is attached: its page lists the
	// controls, policies and requirements the document supports. The API masks the
	// link for a reader who cannot see evidence in the document's domain.
	interface Props {
		// The document, as the API serves it; a policy has no `evidence` of its own.
		parent?: Record<string, any> | null;
		class?: string;
	}
	let { parent, class: classes = '' }: Props = $props();
</script>

{#if parent?.evidence?.id}
	<Anchor
		href={`/evidences/${parent.evidence.id}`}
		breadcrumbAction="push"
		class="btn btn-sm preset-tonal-surface gap-1.5 {classes}"
	>
		<i class="fa-solid fa-receipt"></i>{m.evidence()}
	</Anchor>
{/if}
