<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import { onMount } from 'svelte';
	import type { SuperForm } from 'sveltekit-superforms';
	import type { CacheLock } from '#lib/utils/types.js';
	import {
		VALIDATION_FLOW_MODEL_URLS,
		type ValidationStageInput
	} from '#lib/utils/validationFlows.js';
	import ValidationStageEditor from './ValidationStageEditor.svelte';

	interface Props {
		form: SuperForm<any>;
		cacheLock?: CacheLock;
		cachedValue?: ValidationStageInput[];
		canAdd?: boolean;
		/** Who could not approve, for lack of access to the linked objects. */
		withoutAccess?: string[];
		/** Approvers set by an administrator: shown by name instead of the pickers. */
		fixedStages?: { name: string; mode: 'any' | 'all'; approvers: string[] }[] | null;
		/** The journey gate they were set for, to check their access too. */
		gateId?: string;
		allowSelf?: boolean;
	}

	let {
		form,
		cacheLock,
		cachedValue = $bindable(),
		canAdd = true,
		withoutAccess = $bindable([]),
		fixedStages = null,
		gateId,
		allowSelf = false
	}: Props = $props();
	const { form: formData, errors } = form;

	const emptyStage = (): ValidationStageInput => ({ name: '', mode: 'any', approvers: [] });

	if (!$formData.stages?.length) $formData.stages = [emptyStage()];
	// Pickers keep their own state, so a removed stage must not hand it to the next one.
	let keys = $state(($formData.stages as unknown[]).map(() => crypto.randomUUID()));
	const stages = $derived($formData.stages as ValidationStageInput[]);

	const setStages = (next: ValidationStageInput[]) =>
		formData.update((data: any) => ({ ...data, stages: next }));

	$effect(() => {
		cachedValue = stages;
	});

	onMount(async () => {
		const cached: ValidationStageInput[] | undefined = await cacheLock?.promise;
		if (!cached?.length) return;
		keys = cached.map(() => crypto.randomUUID());
		setStages($state.snapshot(cached));
	});

	function add() {
		keys = [...keys, crypto.randomUUID()];
		setStages([...stages, emptyStage()]);
	}

	function remove(index: number) {
		keys = keys.filter((_, i) => i !== index);
		setStages(stages.filter((_, i) => i !== index));
	}

	const checkBody = $derived.by(() => {
		const approvers = stages.flatMap((stage) => stage.approvers);
		const body: Record<string, string[]> = {
			users: approvers.flatMap(({ user }) => (user ? [user] : [])),
			teams: approvers.flatMap(({ team }) => (team ? [team] : []))
		};
		const linked = Object.keys(VALIDATION_FLOW_MODEL_URLS).filter(
			(name) => $formData[name]?.length
		);
		for (const name of linked) body[name] = $formData[name];
		return (approvers.length || gateId) && linked.length
			? JSON.stringify({ ...body, step: gateId })
			: '';
	});

	$effect(() => {
		const body = checkBody;
		// The last answer was about other approvers or objects.
		withoutAccess = [];
		if (!body) return;
		const controller = new AbortController();
		const timer = setTimeout(async () => {
			try {
				const response = await fetch('/validation-flows/check-approvers', {
					method: 'POST',
					headers: { 'Content-Type': 'application/json' },
					body,
					signal: controller.signal
				});
				withoutAccess = response.ok ? (await response.json()).without_access : [];
			} catch {
				// The check only warns: approving is checked again on the server.
			}
		}, 300);
		return () => {
			clearTimeout(timer);
			controller.abort();
		};
	});

	const hasErrors = $derived(Boolean($errors.stages));
	// A list is the server's reason; an object marks an empty stage, found before sending.
	const stageError = $derived(Array.isArray($errors.stages) ? $errors.stages[0] : undefined);
</script>

<div class="space-y-3" data-testid="validation-stages">
	{#if fixedStages}
		<div data-testid="fixed-approvers">
			<p class="text-sm font-medium">{m.approvers()}</p>
			{#each fixedStages as stage, index (index)}
				<p class="text-sm">
					{#if fixedStages.length > 1}
						<span class="font-medium"
							>{stage.name || m.validationStageNumber({ number: String(index + 1) })}:</span
						>
					{/if}
					{stage.approvers.join(', ')}
					{#if stage.approvers.length > 1}
						<span class="text-surface-600-400"
							>({stage.mode === 'all'
								? m.validationStageModeAll()
								: m.validationStageModeAny()})</span
						>
					{/if}
				</p>
			{/each}
			{#if fixedStages.every(({ approvers }) => approvers.length)}
				<p class="text-sm text-surface-600-400">{m.journeyGateApproversFixed()}</p>
			{:else}
				<p class="text-sm text-warning-800-200">
					<i class="fa-solid fa-triangle-exclamation mr-1"></i>
					{m.journeyGateDefaultApproversUnavailable()}
				</p>
			{/if}
		</div>
	{/if}
	{#each fixedStages ? [] : stages as stage, index (keys[index])}
		<div
			class={stages.length > 1
				? 'border border-surface-200-800 rounded-lg p-4 space-y-3'
				: 'space-y-3'}
			data-testid="validation-stage"
		>
			{#if stages.length > 1}
				<div class="flex items-center gap-3">
					<span class="text-sm font-semibold whitespace-nowrap"
						>{m.validationStageNumber({ number: String(index + 1) })}</span
					>
					<input
						type="text"
						class="input flex-1"
						maxlength="200"
						placeholder={m.validationStageNamePlaceholder()}
						aria-label={m.validationStageNamePlaceholder()}
						value={stage.name}
						oninput={(event) =>
							setStages(
								stages.map((s, i) => (i === index ? { ...s, name: event.currentTarget.value } : s))
							)}
					/>
					<button
						type="button"
						class="btn btn-sm preset-tonal-surface"
						aria-label={m.removeValidationStage({ number: String(index + 1) })}
						onclick={() => remove(index)}
					>
						<i class="fa-solid fa-trash"></i>
					</button>
				</div>
			{/if}
			<ValidationStageEditor
				{stage}
				{allowSelf}
				onChange={(next) => setStages(stages.map((s, i) => (i === index ? next : s)))}
			/>
		</div>
	{/each}
	{#if hasErrors}
		<p class="text-error-500 text-xs font-medium">{stageError ?? m.validationStageRequired()}</p>
	{/if}
	{#if withoutAccess.length}
		<p class="text-sm text-warning-800-200" role="status">
			<i class="fa-solid fa-triangle-exclamation mr-1"></i>
			{m.validationApproversWithoutAccess({ names: withoutAccess.join(', ') })}
		</p>
	{/if}
	{#if canAdd && !fixedStages}
		<button
			type="button"
			class="btn btn-sm preset-tonal-primary"
			data-testid="add-stage-button"
			onclick={add}
		>
			<i class="fa-solid fa-plus mr-1"></i>{m.addValidationStage()}
		</button>
	{/if}
</div>
