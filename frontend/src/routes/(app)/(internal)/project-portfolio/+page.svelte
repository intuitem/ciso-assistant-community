<script lang="ts">
	import type { PageData } from './$types';
	import { m } from '#paraglide/messages.js';
	import { getLocale } from '#paraglide/runtime.js';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { formatDateOrDateTime } from '#lib/utils/datetime.js';

	let { data }: { data: PageData } = $props();
</script>

<div class="card bg-white p-4 shadow-sm">
	{#if data.rows.length === 0}
		<p class="text-sm text-surface-600-400">{m.noProjectJourney()}</p>
	{:else}
		<table class="w-full text-sm" data-testid="project-portfolio">
			<thead class="text-left text-surface-600-400">
				<tr class="border-b border-surface-200-800">
					<th class="p-2">{m.project()}</th>
					<th class="p-2">{m.domain()}</th>
					<th class="p-2">{m.journey()}</th>
					<th class="p-2">{m.progress()}</th>
					<th class="p-2">{m.currentStep()}</th>
					<th class="p-2">{m.nextGate()}</th>
					<th class="p-2">{m.lastUpdate()}</th>
				</tr>
			</thead>
			<tbody>
				{#each data.rows as row (row.project.id)}
					<tr class="border-b border-surface-100-900 align-top">
						<td class="p-2">
							<Anchor href="/projects/{row.project.id}" class="font-medium hover:text-violet-600">
								{#if row.project.ref_id}<span class="font-mono">{row.project.ref_id}</span>{/if}
								{row.project.name}
							</Anchor>
						</td>
						<td class="p-2">{row.folder.str}</td>
						<td class="p-2">
							<Anchor href="/journeys/{row.journey.id}" class="hover:text-violet-600">
								{row.journey.name}
							</Anchor>
						</td>
						<td class="p-2 min-w-32">
							<div class="h-2 rounded-full bg-surface-200-800">
								<div
									class="h-2 rounded-full bg-violet-500"
									style="width: {row.total ? (row.done / row.total) * 100 : 0}%"
								></div>
							</div>
							<span class="text-xs text-surface-600-400">{row.done}/{row.total}</span>
						</td>
						<td class="p-2">{row.current_step ?? '--'}</td>
						<td class="p-2">
							{#if row.next_gate}
								<div>{row.next_gate.title}</div>
								{#if row.next_gate.validation}
									<Anchor
										href="/validation-flows/{row.next_gate.validation.id}"
										class="inline-flex items-center gap-2 text-xs text-surface-600-400 hover:text-violet-600"
									>
										<i class="fa-solid fa-stamp"></i>
										<span class="font-mono">{row.next_gate.validation.ref_id}</span>
										<span class="font-medium">{safeTranslate(row.next_gate.validation.status)}</span
										>
									</Anchor>
								{/if}
							{:else}
								<span class="text-success-600-400">{m.allGatesPassed()}</span>
							{/if}
						</td>
						<td class="p-2 whitespace-nowrap">
							{formatDateOrDateTime(row.updated_at, getLocale())}
						</td>
					</tr>
				{/each}
			</tbody>
		</table>
	{/if}
</div>
