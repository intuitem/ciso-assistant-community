<script lang="ts" module>
	import { m } from '#paraglide/messages.js';

	/** What a trust center is usually made of. `kind` is the first item of the new group. */
	export const STARTERS = [
		{
			icon: 'fa-certificate',
			title: m.portalCertifications,
			help: m.portalCertificationsHelp,
			kind: 'certificationDocument',
			target: {}
		},
		{
			icon: 'fa-chart-pie',
			title: m.compliance,
			help: m.portalComplianceHelp,
			kind: 'framework',
			target: {}
		},
		{
			icon: 'fa-file-lines',
			title: m.documents,
			help: m.portalDocumentsHelp,
			kind: 'certificationDocument',
			target: { dest: 'document' }
		},
		{
			icon: 'fa-shield-halved',
			title: m.controls,
			help: m.portalControlsHelp,
			kind: 'control',
			target: {}
		},
		{
			icon: 'fa-building',
			title: m.subprocessors,
			help: m.portalSubprocessorsHelp,
			kind: 'subprocessor',
			target: {}
		},
		{
			icon: 'fa-circle-question',
			title: m.questions,
			help: m.portalQuestionsHelp,
			kind: 'question',
			target: {}
		},
		{
			icon: 'fa-bell',
			title: m.updates,
			help: m.portalUpdatesHelp,
			kind: 'update',
			target: {}
		},
		{
			icon: 'fa-align-left',
			title: m.portalApproach,
			help: m.portalApproachHelp,
			kind: 'text',
			target: {}
		},
		{
			icon: 'fa-link',
			title: m.portalLinks,
			help: m.portalLinksHelp,
			kind: 'external',
			target: {}
		}
	] as const;
	export type Starter = (typeof STARTERS)[number];
</script>

<script lang="ts">
	let { onpick, onblank }: { onpick: (starter: Starter) => void; onblank: () => void } = $props();
</script>

{#snippet choice(icon: string, title: string, help: string, onclick: () => void)}
	<button
		type="button"
		{onclick}
		class="flex items-start gap-3 rounded-xl border border-surface-200-800 bg-white p-4 text-left hover:border-primary-500 dark:bg-surface-950"
	>
		<i class="fa-solid {icon} mt-1 w-5 text-center text-primary-500" aria-hidden="true"></i>
		<span class="min-w-0">
			<span class="block font-semibold">{title}</span>
			<span class="block text-sm text-surface-600-400">{help}</span>
		</span>
	</button>
{/snippet}

<section id="section-starter" class="card bg-surface-50-950 p-6">
	<h2 class="text-lg font-semibold">{m.portalStarterTitle()}</h2>
	<p class="mb-4 text-sm text-surface-600-400">{m.portalStarterHelp()}</p>
	<div class="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
		{#each STARTERS as s}
			{@render choice(s.icon, s.title(), s.help(), () => onpick(s))}
		{/each}
		{@render choice('fa-layer-group', m.portalBlankGroup(), m.portalBlankGroupHelp(), onblank)}
	</div>
</section>
