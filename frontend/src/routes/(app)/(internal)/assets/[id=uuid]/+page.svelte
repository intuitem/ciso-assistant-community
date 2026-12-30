<script lang="ts">
	import type { PageData } from './$types';
	import DetailView from '#lib/components/DetailView/DetailView.svelte';
	import TierCard from '#lib/components/DetailView/TierCard.svelte';
	import SignOffsCard from '#lib/components/Assets/SignOffsCard.svelte';
	import ObjectivesComparisonTable from '#lib/components/Assets/ObjectivesComparisonTable.svelte';
	import { m } from '#paraglide/messages.js';

	interface Props {
		data: PageData;
	}

	let { data }: Props = $props();
</script>

<DetailView {data}>
	{#snippet widgets()}
		<div class="h-full flex flex-col space-y-4">
			<TierCard object={data.data} urlModel="assets" />
			<SignOffsCard assetId={data.data.id} />
			<div class="card p-4 bg-surface-50-950 shadow-xs grow">
				<ObjectivesComparisonTable
					comparisons={data.data.security_objectives_comparison}
					title={m.securityObjectives()}
					icon="fa-shield-halved"
				/>

				<ObjectivesComparisonTable
					comparisons={data.data.recovery_objectives_comparison}
					title={m.recoveryIndicators()}
					icon="fa-bullseye"
					uppercaseLabels={true}
				/>
			</div>
		</div>
	{/snippet}
</DetailView>
