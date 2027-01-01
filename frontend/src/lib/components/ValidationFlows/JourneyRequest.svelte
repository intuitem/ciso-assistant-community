<script lang="ts">
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import { formatDateOrDateTime } from '#lib/utils/datetime.js';
	import { m } from '#paraglide/messages.js';
	import { getLocale } from '#paraglide/runtime.js';

	interface Props {
		/** `journey_request` of a validation flow: what to know before deciding. */
		request: any;
	}

	let { request }: Props = $props();

	const names = (items: { str: string }[]) => items.map(({ str }) => str).join(', ');
</script>

{#snippet link(target: { id: string | null; name: string }, model: string)}
	{#if target.id}
		<Anchor href="/{model}/{target.id}" class="anchor font-semibold">{target.name}</Anchor>
	{:else}
		<span class="font-semibold">{target.name}</span>
	{/if}
{/snippet}

<div
	class="mb-4 rounded-lg border border-primary-300-700 bg-primary-50-950 p-3 text-sm space-y-2"
	data-testid="journey-request"
>
	<p>
		<i class="fa-solid fa-signature mr-2"></i>
		<span class="font-semibold">{request.step}</span>
		{#if request.project}
			· {m.project()}: {@render link(request.project, 'projects')}
		{/if}
		{#if request.journey}
			· {m.journey()}: {@render link(request.journey, 'journeys')}
		{/if}
	</p>
	{#if request.open_steps?.length}
		<p class="text-warning-800-200" data-testid="journey-request-open-steps">
			<i class="fa-solid fa-triangle-exclamation mr-1"></i>
			{m.gateRequestOpenSteps({
				steps: request.open_steps.map((step: any) => step.title).join(', ')
			})}
		</p>
	{/if}
	{#if request.tier_changes?.length}
		<div data-testid="journey-request-tier-changes">
			<p class="font-medium">{m.gateRequestTierChanges()}</p>
			<ul class="list-disc pl-5">
				{#each request.tier_changes as change (change.at)}
					<li>
						{change.from} → {change.to}, {formatDateOrDateTime(
							change.at,
							getLocale()
						)}{change.changed_by ? `, ${change.changed_by}` : ''}{change.note
							? `: ${change.note}`
							: ''}
					</li>
				{/each}
			</ul>
		</div>
	{/if}
	{#if request.left_out?.length || request.left_out_hidden}
		<div class="text-warning-800-200" data-testid="journey-request-left-out">
			{#if request.left_out.length}
				<p>
					<i class="fa-solid fa-triangle-exclamation mr-1"></i>
					{m.gateRequestLeftOut({ names: names(request.left_out) })}
				</p>
			{/if}
			{#if request.left_out_hidden}
				<p>
					<i class="fa-solid fa-triangle-exclamation mr-1"></i>
					{m.gateRequestLeftOutHidden({ count: String(request.left_out_hidden) })}
				</p>
			{/if}
		</div>
	{/if}
	{#if request.not_covered?.length}
		<p>{m.gateNotCovered({ names: names(request.not_covered) })}</p>
	{/if}
	{#if request.not_covered_hidden}
		<p>{m.gateNotCoveredHidden({ count: String(request.not_covered_hidden) })}</p>
	{/if}
</div>
