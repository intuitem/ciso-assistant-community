<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import { untrack } from 'svelte';
	import { defaults, superForm } from 'sveltekit-superforms';
	import { zod4 as zod } from 'sveltekit-superforms/adapters';
	import { z } from 'zod';
	import ValidationStagesField from '#lib/components/ValidationFlows/ValidationStagesField.svelte';
	import {
		validationFlowErrorMessage,
		validationFlowModelLabels,
		type ValidationStageInput
	} from '#lib/utils/validationFlows.js';
	import { getModalStore, type ModalStore } from './stores';

	interface Props {
		parent: any;
		/** The step's request-approval route: PUT sends the request. */
		endpoint: string;
		stepId: string;
		stepTitle: string;
		/** What GET on the same route answers. */
		preview: {
			/** Set by an administrator; empty when the requester chooses. */
			default_approvers: { name: string; mode: 'any' | 'all'; approvers: string[] }[];
			suggested_approver: { type: 'user' | 'team'; id: string } | null;
			open_steps: { id: string; title: string }[];
			linked_work: { type: string; id: string; str: string }[];
			hidden_work: number;
			not_covered: { id: string; str: string }[];
			not_covered_hidden: number;
		};
		onSuccess: () => void;
	}

	let { parent, endpoint, stepId, stepTitle, preview, onSuccess }: Props = $props();

	const modalStore: ModalStore = getModalStore();
	const thisModal = $modalStore[0];
	const typeLabels = validationFlowModelLabels();
	const fixed = $derived(preview.default_approvers.length > 0);

	const workTypes = untrack(() => [...new Set(preview.linked_work.map(({ type }) => type))]);
	const schema = z.object({
		stages: z.array(z.any()),
		request_notes: z.string(),
		validation_deadline: z.string(),
		...Object.fromEntries(workTypes.map((type) => [type, z.array(z.string())]))
	});
	const form = superForm(
		defaults(
			untrack(() => ({
				stages: [
					{
						name: '',
						mode: 'any',
						approvers: preview.suggested_approver
							? [
									{
										user: null,
										team: null,
										[preview.suggested_approver.type]: preview.suggested_approver.id
									}
								]
							: []
					}
				],
				request_notes: '',
				validation_deadline: '',
				...Object.fromEntries(
					workTypes.map((type) => [
						type,
						preview.linked_work.filter((item) => item.type === type).map(({ id }) => id)
					])
				)
			})) as any,
			zod(schema)
		),
		{ id: 'request-approval', SPA: true, dataType: 'json', taintedMessage: false }
	);
	const formData = form.form as any;
	const { errors } = form as any;

	let more = $state(false);
	let withoutAccess: string[] = $state([]);
	let isSubmitting = $state(false);
	let errorMessage = $state('');
	const incomplete = $derived(
		!fixed && $formData.stages.some((stage: ValidationStageInput) => !stage.approvers.length)
	);

	// The way out of the warning is there: leave the work out.
	$effect(() => {
		if (withoutAccess.length) more = true;
	});

	$effect(() => {
		if (!incomplete) $errors = {};
	});

	function toggleWork(type: string, id: string, included: boolean) {
		const others = $formData[type].filter((other: string) => other !== id);
		$formData[type] = included ? [...others, id] : others;
	}

	async function send() {
		if (isSubmitting) return;
		errorMessage = '';
		const { validation_deadline, ...data } = $formData;
		$errors = incomplete ? { stages: [m.validationStageRequired()] } : {};
		if (incomplete) return;
		isSubmitting = true;
		try {
			const response = await fetch(endpoint, {
				method: 'PUT',
				headers: { 'Content-Type': 'application/json' },
				// Without any list of objects, the server would add all the linked work.
				body: JSON.stringify({
					assets: [],
					...data,
					...(fixed ? { stages: undefined } : {}),
					...(validation_deadline ? { validation_deadline } : {})
				})
			});
			if (!response.ok) {
				errorMessage =
					validationFlowErrorMessage(await response.json().catch(() => null)) ??
					m.anErrorOccurred();
				return;
			}
			// Escape may have closed it meanwhile: another dialog could be in its place.
			if (thisModal && $modalStore[0] === thisModal) parent.onClose();
			onSuccess();
		} catch {
			errorMessage = m.anErrorOccurred();
		} finally {
			isSubmitting = false;
		}
	}
</script>

{#if $modalStore[0]}
	<div
		class="card bg-surface-50-950 p-6 w-full max-w-3xl max-h-[90vh] overflow-y-auto shadow-xl space-y-5"
		data-testid="request-approval-modal"
	>
		<header class="flex justify-between items-start gap-4">
			<div>
				<h2 class="text-xl font-bold">{m.requestApproval()}</h2>
				<p class="text-sm text-surface-600-400">{stepTitle}</p>
			</div>
			<button
				type="button"
				class="text-surface-500 hover:text-surface-700"
				onclick={parent.onClose}
				disabled={isSubmitting}
				aria-label={m.close()}
			>
				<i class="fa-solid fa-times text-xl"></i>
			</button>
		</header>

		{#if preview.open_steps.length}
			<div class="text-sm text-warning-800-200" data-testid="request-approval-open-steps">
				<i class="fa-solid fa-triangle-exclamation mr-1"></i>
				{m.gateOpenSteps({ steps: preview.open_steps.map(({ title }) => title).join(', ') })}
			</div>
		{/if}

		<ValidationStagesField
			{form}
			canAdd={more}
			bind:withoutAccess
			fixedStages={fixed ? preview.default_approvers : null}
			gateId={fixed ? stepId : undefined}
		/>
		{#if withoutAccess.length}
			<p class="text-sm text-surface-600-400">{m.gateWithoutAccessHint()}</p>
		{/if}

		<div>
			<label for="request-approval-notes" class="block text-sm font-medium mb-2">
				{m.approvalMessage()}
			</label>
			<textarea
				id="request-approval-notes"
				bind:value={$formData.request_notes}
				class="textarea w-full"
				rows={3}
				placeholder={m.approvalMessagePlaceholder()}
			></textarea>
		</div>

		<button
			type="button"
			class="text-sm font-medium hover:text-primary-700"
			aria-expanded={more}
			data-testid="request-approval-more"
			onclick={() => (more = !more)}
		>
			<i class="fa-solid {more ? 'fa-chevron-down' : 'fa-chevron-right'} text-xs mr-1"></i>
			{m.more()}
		</button>
		{#if more}
			<div class="space-y-4">
				<div>
					<label for="request-approval-deadline" class="block text-sm font-medium mb-2">
						{m.validationDeadline()}
					</label>
					<input
						id="request-approval-deadline"
						type="date"
						class="input w-fit"
						bind:value={$formData.validation_deadline}
					/>
				</div>
				{#if preview.linked_work.length}
					<fieldset class="space-y-1">
						<legend class="text-sm font-medium mb-1">{m.gateSignedOffWork()}</legend>
						{#each preview.linked_work as item (item.id)}
							<label class="flex items-center gap-2 text-sm">
								<input
									type="checkbox"
									class="checkbox"
									checked={$formData[item.type].includes(item.id)}
									onchange={(event) => toggleWork(item.type, item.id, event.currentTarget.checked)}
								/>
								{item.str}
								<span class="text-surface-600-400">({typeLabels[item.type]})</span>
							</label>
						{/each}
					</fieldset>
				{/if}
			</div>
		{/if}

		{#if preview.hidden_work || preview.not_covered.length || preview.not_covered_hidden}
			<div class="text-sm text-surface-600-400 space-y-1" data-testid="request-approval-left-out">
				{#if preview.hidden_work}
					<p>{m.gateHiddenWork({ count: String(preview.hidden_work) })}</p>
				{/if}
				{#if preview.not_covered.length}
					<p>
						{m.gateNotCovered({ names: preview.not_covered.map(({ str }) => str).join(', ') })}
					</p>
				{/if}
				{#if preview.not_covered_hidden}
					<p>{m.gateNotCoveredHidden({ count: String(preview.not_covered_hidden) })}</p>
				{/if}
			</div>
		{/if}

		{#if errorMessage}
			<div
				class="alert preset-filled-error-500 text-sm p-3 rounded"
				role="alert"
				aria-live="assertive"
			>
				{errorMessage}
			</div>
		{/if}

		<footer class="flex justify-end space-x-2">
			<button
				type="button"
				class="btn preset-tonal-surface border border-surface-500"
				onclick={parent.onClose}
				disabled={isSubmitting}
			>
				{m.cancel()}
			</button>
			<button
				type="button"
				class="btn preset-filled-primary-500"
				data-testid="request-approval-send"
				onclick={send}
				disabled={isSubmitting}
			>
				<i class="fa-solid {isSubmitting ? 'fa-spinner fa-spin' : 'fa-paper-plane'} mr-2"></i>
				{m.requestApproval()}
			</button>
		</footer>
	</div>
{/if}
