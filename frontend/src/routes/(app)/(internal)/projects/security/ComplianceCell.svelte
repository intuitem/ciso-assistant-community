<script lang="ts">
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import { type ProjectRow } from '#lib/utils/projectSecurity.js';
	import { m } from '#paraglide/messages.js';
	import Bar from './Bar.svelte';

	interface Props {
		cell: ProjectRow['compliance'];
		meta: ProjectRow;
	}

	let { cell, meta }: Props = $props();
</script>

{#if cell?.audits.length === 0}
	<!-- There may be one that the reader may not open. -->
	<span class="text-surface-600-400">--</span>
{:else if cell}
	{#if cell.applicable === 0}
		<div>{m.nothingToCount()}</div>
	{:else if cell.percent === null}
		<div>{m.notAssessed()}</div>
	{:else}
		<Bar percent={cell.percent} label="{cell.percent}%" />
	{/if}
	{#if cell.audits.length === 1}
		<Anchor
			href="/compliance-assessments/{cell.audits[0]}"
			label={m.complianceAssessment()}
			class="anchor"
			stopPropagation>{m.auditsCounted({ count: 1 })}</Anchor
		>
	{:else}
		<span class="text-surface-600-400">{m.auditsCounted({ count: cell.audits.length })}</span>
	{/if}
{:else}
	<span class="text-surface-600-400">{meta.situation ? m.noAuditLinked() : '--'}</span>
{/if}
