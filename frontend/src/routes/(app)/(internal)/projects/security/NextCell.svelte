<script lang="ts">
	import { daysSince, type ProjectRow } from '#lib/utils/projectSecurity.js';
	import { m } from '#paraglide/messages.js';

	interface Props {
		cell: ProjectRow['next'];
		[key: string]: any;
	}

	let { cell }: Props = $props();
</script>

{#if !cell}
	--
{:else if cell.kind === 'qualify'}
	{m.qualify()}
{:else if cell.kind === 'start'}
	{m.startSecurityPath()}
{:else if cell.kind === 'issues'}
	{m.resolveSeriousIssues()}
{:else if cell.kind === 'step'}
	{cell.title}
{:else if cell.approvers?.length}
	{m.approvalExpectedFrom({ approvers: cell.approvers.join(', ') })}
	{#if cell.since}
		<div class="text-surface-600-400">
			{m.since()}: {m.daysWaiting({ count: daysSince(cell.since) })}
		</div>
	{/if}
{:else}
	{m.approvalPending()}
{/if}
