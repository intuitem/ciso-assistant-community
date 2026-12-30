<script lang="ts">
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import { formatDateOrDateTime } from '#lib/utils/datetime.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { validationStatusColor } from '#lib/utils/validationFlows.js';
	import { m } from '#paraglide/messages.js';
	import { getLocale } from '#paraglide/runtime.js';

	interface Props {
		/** `approval` of a journey step: only its status when the request is out of sight. */
		approval: {
			status: string;
			id?: string;
			ref_id?: string;
			current_approvers?: string[];
			decided_by?: string | null;
			decided_at?: string | null;
		};
	}

	let { approval }: Props = $props();
</script>

<span
	class="flex flex-wrap items-center gap-2 text-sm text-surface-600-400"
	data-testid="gate-approval"
>
	<span class="rounded-full px-2 py-0.5 text-[11px] {validationStatusColor(approval.status)}"
		>{safeTranslate(approval.status)}</span
	>
	{#if approval.id}
		<Anchor
			href="/validation-flows/{approval.id}"
			breadcrumbAction="push"
			label={approval.ref_id}
			class="anchor">{approval.ref_id}</Anchor
		>
		{#if approval.status === 'submitted'}
			{m.gateWaitingFor({ approvers: (approval.current_approvers ?? []).join(', ') })}
		{:else if approval.decided_by}
			{approval.decided_by}, {formatDateOrDateTime(approval.decided_at ?? null, getLocale())}
		{/if}
	{/if}
</span>
