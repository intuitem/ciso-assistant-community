<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import DomainBoard from './DomainBoard.svelte';
	import type { PageData } from './$types';

	interface Props {
		data: PageData;
	}

	let { data }: Props = $props();
</script>

<div class="flex h-[calc(100vh-12rem)] flex-col">
	<div class="min-h-0 flex-1">
		<!-- Both: without the receiving tree every domain reads as unable to accept
		     children, which renders a board that rejects every move. -->
		{#if data.movableTree && data.receivingTree}
			<DomainBoard
				movableTree={data.movableTree}
				receivingTree={data.receivingTree}
				folderModel={data.folderModel}
			/>
		{:else}
			<div
				class="flex h-full items-center justify-center rounded-base border border-dashed border-surface-300-700 bg-surface-50-950 text-surface-500"
			>
				<div class="text-center">
					<i class="fa-solid fa-sitemap mb-3 text-4xl text-surface-300"></i>
					<p class="text-sm">{m.errorFetching()}</p>
				</div>
			</div>
		{/if}
	</div>
</div>
