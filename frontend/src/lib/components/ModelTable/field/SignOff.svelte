<script lang="ts">
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { validationStatusColor } from '#lib/utils/validationFlows.js';
	import { m } from '#paraglide/messages.js';

	interface Props {
		/** `approvers` only when the reader may view the request. */
		cell: { status: string; approvers?: string[] } | null | undefined;
		[key: string]: any;
	}

	let { cell }: Props = $props();

	const label = $derived.by(() => {
		if (!cell) return '--';
		if (cell.status === 'not_requested') return m.signOffNotRequested();
		if (cell.status === 'skipped') return m.signOffSkipped();
		if (cell.status === 'accepted') return m.approved();
		if (cell.status !== 'submitted') return safeTranslate(cell.status);
		return cell.approvers?.length
			? m.gateWaitingFor({ approvers: cell.approvers.join(', ') })
			: m.approvalPending();
	});
</script>

{#if cell}
	<span class="inline-block rounded-md px-2 py-0.5 text-xs {validationStatusColor(cell.status)}"
		>{label}</span
	>
{:else}
	--
{/if}
