<script lang="ts">
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import GateApproval from '#lib/components/ValidationFlows/GateApproval.svelte';
	import { m } from '#paraglide/messages.js';

	let { assetId }: { assetId: string } = $props();

	let signOffs: any[] = $state([]);
	$effect(() => {
		// Aborted when the asset changes, so a late answer cannot land on another one.
		const controller = new AbortController();
		signOffs = [];
		fetch(`/assets/${assetId}/sign-offs`, { signal: controller.signal })
			.then((res) => (res.ok ? res.json() : []))
			.then((rows) => (signOffs = Array.isArray(rows) ? rows : []))
			.catch(() => {});
		return () => controller.abort();
	});
</script>

<!-- Most assets are never signed off: no card until one is. -->
{#if signOffs.length}
	<div
		class="card p-4 bg-surface-50-950 border border-surface-200-800 flex flex-col gap-3"
		data-testid="sign-offs-card"
	>
		<h3 class="font-semibold text-surface-950-50">
			<i class="fa-solid fa-signature mr-2"></i>{m.gateSignOffs()}
		</h3>
		<ul class="space-y-3 text-sm">
			{#each signOffs as signOff (signOff.id)}
				<li class="space-y-1">
					<div>
						{signOff.title}
						{#if signOff.project?.id}
							· <Anchor href="/projects/{signOff.project.id}" class="anchor"
								>{signOff.project.str}</Anchor
							>
						{/if}
					</div>
					<GateApproval approval={signOff.approval} />
				</li>
			{/each}
		</ul>
	</div>
{/if}
