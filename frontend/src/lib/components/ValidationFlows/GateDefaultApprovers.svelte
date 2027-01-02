<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import { untrack } from 'svelte';
	import { validationFlowErrorMessage } from '#lib/utils/validationFlows.js';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import ApproversRule, { type ApproversRuleInput } from './ApproversRule.svelte';

	interface Props {
		endpoint: string;
		gate: {
			key: string;
			title: string;
			stages: ApproversRuleInput['stages'];
			domains: { folder: { id: string }; stages: ApproversRuleInput['stages'] }[];
		};
	}

	let { endpoint, gate }: Props = $props();
	const toastStore = getToastStore();

	let everywhere: ApproversRuleInput = $state.raw({ stages: untrack(() => gate.stages) });
	let exceptions: { key: string; rule: ApproversRuleInput }[] = $state.raw(
		untrack(() => gate.domains).map(({ folder, stages }) => ({
			key: folder.id,
			rule: { domain: folder.id, stages }
		}))
	);
	let isSaving = $state(false);
	let errorMessage = $state('');

	const isEmpty = ({ stages }: ApproversRuleInput) =>
		stages.length <= 1 && !stages[0]?.approvers.length;
	const isIncomplete = ({ stages }: ApproversRuleInput) =>
		!stages.length || stages.some(({ approvers }) => !approvers.length);

	async function save() {
		const rules = exceptions.map(({ rule }) => rule);
		if ((!isEmpty(everywhere) && isIncomplete(everywhere)) || rules.some(isIncomplete)) {
			errorMessage = m.validationStageRequired();
			return;
		}
		if (rules.some(({ domain }) => !domain)) {
			errorMessage = m.defaultApproversDomainRequired();
			return;
		}
		errorMessage = '';
		isSaving = true;
		try {
			const response = await fetch(endpoint, {
				method: 'PUT',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({
					step: gate.key,
					stages: isEmpty(everywhere) ? [] : everywhere.stages,
					domains: rules.map(({ domain, stages }) => ({ folder: domain, stages }))
				})
			});
			if (!response.ok) {
				errorMessage =
					validationFlowErrorMessage(await response.json().catch(() => null)) ??
					m.anErrorOccurred();
				return;
			}
			toastStore.trigger({
				message: m.defaultApproversSaved(),
				background: 'preset-filled-success-500'
			});
		} catch {
			errorMessage = m.anErrorOccurred();
		} finally {
			isSaving = false;
		}
	}
</script>

<section
	class="border border-surface-200-800 rounded-lg p-4 space-y-4"
	data-testid="default-approvers-{gate.key}"
>
	<h3 class="font-semibold">{gate.title}</h3>
	<ApproversRule rule={everywhere} onChange={(rule) => (everywhere = rule)} />

	<div class="space-y-3">
		<div>
			<h4 class="text-sm font-semibold">{m.defaultApproversExceptions()}</h4>
			<p class="text-sm text-surface-600-400">{m.defaultApproversExceptionsHelp()}</p>
		</div>
		{#each exceptions as { key, rule } (key)}
			<div class="border-l-2 border-surface-300-700 pl-4 space-y-3">
				<ApproversRule
					perDomain
					{rule}
					onChange={(next) =>
						(exceptions = exceptions.map((other) =>
							other.key === key ? { key, rule: next } : other
						))}
				/>
				<button
					type="button"
					class="btn btn-sm preset-tonal-surface"
					onclick={() => (exceptions = exceptions.filter((other) => other.key !== key))}
				>
					<i class="fa-solid fa-trash mr-1"></i>{m.defaultApproversRemoveException()}
				</button>
			</div>
		{/each}
		<button
			type="button"
			class="btn btn-sm preset-tonal-primary"
			data-testid="add-exception"
			onclick={() =>
				(exceptions = [...exceptions, { key: crypto.randomUUID(), rule: { stages: [] } }])}
		>
			<i class="fa-solid fa-plus mr-1"></i>{m.defaultApproversAddException()}
		</button>
	</div>

	{#if errorMessage}
		<p class="text-error-500 text-sm" role="alert">{errorMessage}</p>
	{/if}
	<div class="flex justify-end">
		<button
			type="button"
			class="btn preset-filled-primary-500"
			data-testid="save-default-approvers"
			onclick={save}
			disabled={isSaving}
		>
			{m.save()}
		</button>
	</div>
</section>
