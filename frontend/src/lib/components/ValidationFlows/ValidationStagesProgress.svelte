<script lang="ts">
	import { formatDateOrDateTime } from '#lib/utils/datetime.js';
	import { formatActorName } from '#lib/utils/helpers.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { m } from '#paraglide/messages.js';
	import { getLocale } from '#paraglide/runtime.js';

	let { stages }: { stages: any[] } = $props();

	const DECISION_ICONS: Record<string, string> = {
		pending: 'fa-regular fa-clock text-surface-500',
		approved: 'fa-solid fa-circle-check text-green-600',
		rejected: 'fa-solid fa-circle-xmark text-red-600',
		change_requested: 'fa-solid fa-pencil text-orange-600'
	};
</script>

<ol class="flex flex-col gap-3" data-testid="validation-stages-progress">
	{#each stages as stage}
		<li
			class="border rounded-lg p-3 {stage.status === 'active'
				? 'border-primary-500'
				: 'border-surface-200-800'}"
			aria-current={stage.status === 'active' ? 'step' : undefined}
		>
			<div class="flex flex-wrap items-center gap-2 mb-2 text-sm">
				<span class="font-semibold"
					>{stage.name || m.validationStageNumber({ number: String(stage.order) })}</span
				>
				<span class="badge preset-tonal-surface text-xs">{safeTranslate(stage.status)}</span>
				{#if stage.approvers.length > 1}
					<span class="text-xs text-surface-600-400">
						{stage.mode === 'all' ? m.validationStageModeAll() : m.validationStageModeAny()}
					</span>
				{/if}
			</div>
			<ul class="space-y-1 text-sm">
				{#each stage.approvers as approver}
					<li class="flex flex-wrap items-baseline gap-2">
						<i class={DECISION_ICONS[approver.decision]} aria-hidden="true"></i>
						<span>
							{#if approver.team}
								<i class="fa-solid fa-users mr-1 text-surface-500" aria-hidden="true"></i>
								{approver.team.str}
							{:else}
								{formatActorName(approver.user) || '--'}
							{/if}
						</span>
						<span class="text-xs text-surface-600-400">
							{safeTranslate(approver.decision)}
							{#if approver.team && approver.decided_by}
								· {formatActorName(approver.decided_by)}
							{/if}
							{#if approver.decided_at}
								· {formatDateOrDateTime(approver.decided_at, getLocale())}
							{/if}
						</span>
					</li>
				{/each}
			</ul>
		</li>
	{/each}
</ol>
