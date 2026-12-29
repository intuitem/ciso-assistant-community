<script lang="ts">
	import ValidationStageEditor from '#lib/components/ValidationFlows/ValidationStageEditor.svelte';
	import {
		VALIDATION_FLOW_MODEL_URLS,
		validationFlowModelLabels
	} from '#lib/utils/validationFlows.js';
	import { m } from '#paraglide/messages.js';
	import { setContext } from 'svelte';
	import ObjectPicker from './ObjectPicker.svelte';

	interface Props {
		/** The step's action_config, edited in place like the rest of the inspector. */
		config: any;
		onChange: () => void;
	}

	let { config = $bindable(), onChange }: Props = $props();

	// Opening a step must not remove an approver its author cannot see.
	setContext('formKeepsHiddenLinks', true);

	// Imported steps can leave these out.
	config.objects ??= [];
	for (const stage of config.stages)
		for (const approver of stage.approvers ?? [])
			if ('from' in approver) approver.fallback ??= { user: '' };

	const objectLabels = validationFlowModelLabels();
	// Pickers keep their own state, so a removed stage must not hand it to the next one.
	let keys = $state<string[]>(config.stages.map(() => crypto.randomUUID()));

	const isFixed = (approver: any) => !('from' in approver);
	const fixedOf = (stage: any) => ({
		name: stage.name ?? '',
		mode: stage.mode ?? 'any',
		approvers: stage.approvers
			.filter(isFixed)
			.map((a: any) => ({ user: a.user ?? null, team: a.team ?? null }))
	});
	const fromRun = (stage: any) => stage.approvers.find((a: any) => !isFixed(a));

	function setFixed(stage: any, next: any) {
		stage.mode = next.mode;
		stage.approvers = [
			...next.approvers.map((a: any) => (a.user ? { user: a.user } : { team: a.team })),
			...stage.approvers.filter((a: any) => !isFixed(a))
		];
		onChange();
	}

	function toggleFromRun(stage: any, on: boolean) {
		stage.approvers = stage.approvers.filter(isFixed);
		if (on) stage.approvers = [...stage.approvers, { from: '', fallback: { user: '' } }];
		onChange();
	}

	function addStage() {
		keys = [...keys, crypto.randomUUID()];
		config.stages = [...config.stages, { name: '', mode: 'any', approvers: [] }];
		onChange();
	}

	function removeStage(index: number) {
		keys = keys.filter((_, i) => i !== index);
		config.stages = config.stages.filter((_: any, i: number) => i !== index);
		onChange();
	}

	function setObjects(objects: any[]) {
		config.objects = objects;
		onChange();
	}
</script>

<div class="space-y-3" data-testid="approval-config">
	<label class="block">
		<span class="text-xs font-medium text-surface-700-300">{m.approvalMessage()}</span>
		<textarea
			class="input w-full text-sm"
			rows="3"
			placeholder={m.approvalMessagePlaceholder()}
			bind:value={config.message}
			oninput={onChange}
			data-testid="approval-message"
		></textarea>
	</label>

	{#each config.stages as stage, index (keys[index])}
		{@const source = fromRun(stage)}
		<fieldset
			class="border border-surface-200-800 rounded-base p-2 space-y-2"
			data-testid="approval-stage"
		>
			<legend class="text-xs font-semibold px-1">
				{m.validationStageNumber({ number: String(index + 1) })}
			</legend>
			<div class="flex items-center gap-1">
				<input
					type="text"
					class="input flex-1 text-xs"
					maxlength="200"
					placeholder={m.validationStageNamePlaceholder()}
					aria-label={m.validationStageNamePlaceholder()}
					bind:value={stage.name}
					oninput={onChange}
				/>
				{#if config.stages.length > 1}
					<button
						type="button"
						class="text-error-500 hover:text-error-600 cursor-pointer text-xs px-1"
						aria-label={m.removeValidationStage({ number: String(index + 1) })}
						onclick={() => removeStage(index)}
					>
						<i class="fa-solid fa-xmark"></i>
					</button>
				{/if}
			</div>
			<ValidationStageEditor
				stage={fixedOf(stage)}
				onChange={(next) => setFixed(stage, next)}
				allowSelf
				alwaysShowMode={Boolean(source)}
				portalDropdown
			/>
			<label class="flex items-center gap-2 text-xs">
				<input
					type="checkbox"
					class="checkbox"
					checked={Boolean(source)}
					onchange={(e) => toggleFromRun(stage, e.currentTarget.checked)}
					data-testid="approval-from-run"
				/>
				{m.approvalFromRun()}
			</label>
			{#if source}
				<label class="block">
					<span class="text-xs font-medium text-surface-700-300">{m.approvalFromRunValue()}</span>
					<input
						type="text"
						class="input w-full text-xs font-mono"
						placeholder={'{{nodes.read_control.object.owner}}'}
						bind:value={source.from}
						oninput={onChange}
						data-testid="approval-from-run-value"
					/>
				</label>
				<div>
					<span class="text-xs font-medium text-surface-700-300">{m.approvalFallback()}</span>
					<select
						class="select w-full text-xs mb-1"
						aria-label={m.approvalFallback()}
						value={'team' in source.fallback ? 'team' : 'user'}
						onchange={(e) => {
							source.fallback = { [e.currentTarget.value]: '' };
							onChange();
						}}
					>
						<option value="user">{m.user()}</option>
						<option value="team">{m.team()}</option>
					</select>
					{#if 'team' in source.fallback}
						<ObjectPicker
							field={`fallback_team_${keys[index]}`}
							endpoint="teams"
							bind:value={source.fallback.team}
							{onChange}
						/>
					{:else}
						<ObjectPicker
							field={`fallback_user_${keys[index]}`}
							endpoint="users?is_approver=true"
							bind:value={source.fallback.user}
							{onChange}
						/>
					{/if}
					<p class="text-[10px] text-surface-500">{m.approvalFallbackHint()}</p>
				</div>
			{/if}
		</fieldset>
	{/each}
	<button
		type="button"
		class="text-[10px] text-primary-500 hover:text-primary-600 cursor-pointer font-semibold"
		onclick={addStage}
		data-testid="approval-add-stage"
	>
		<i class="fa-solid fa-plus mr-0.5"></i>{m.addValidationStage()}
	</button>

	<div>
		<div class="flex items-center justify-between mb-1">
			<span class="text-xs font-medium text-surface-700-300">{m.approvalObjects()}</span>
			<button
				type="button"
				class="text-[10px] text-primary-500 hover:text-primary-600 cursor-pointer font-semibold"
				onclick={() => setObjects([...config.objects, { type: 'applied_controls', id: '' }])}
				data-testid="approval-add-object"
			>
				<i class="fa-solid fa-plus mr-0.5"></i>{m.approvalAddObject()}
			</button>
		</div>
		{#each config.objects as object, index (index)}
			<div class="flex items-center gap-1 mb-1">
				<select
					class="select text-xs w-28 min-w-0 shrink-0"
					aria-label={m.objectType()}
					bind:value={object.type}
					onchange={onChange}
				>
					{#each Object.keys(VALIDATION_FLOW_MODEL_URLS) as type}
						<option value={type}>{objectLabels[type]}</option>
					{/each}
				</select>
				<input
					type="text"
					class="input text-xs flex-1 min-w-0 font-mono"
					aria-label={m.approvalObjectId()}
					placeholder={'{{payload.object_id}}'}
					bind:value={object.id}
					oninput={onChange}
				/>
				<button
					type="button"
					class="text-error-500 hover:text-error-600 cursor-pointer text-xs shrink-0"
					aria-label={m.approvalRemoveObject()}
					onclick={() => setObjects(config.objects.filter((_: any, i: number) => i !== index))}
				>
					<i class="fa-solid fa-xmark"></i>
				</button>
			</div>
		{/each}
		<p class="text-[10px] text-surface-500">{m.approvalObjectsHint()}</p>
	</div>

	<label class="block">
		<span class="text-xs font-medium text-surface-700-300">{m.approvalDeadlineDays()}</span>
		<input
			type="number"
			min="1"
			max="3650"
			class="input w-full text-sm"
			value={config.deadline_days}
			oninput={(e) => {
				config.deadline_days = e.currentTarget.value ? Number(e.currentTarget.value) : null;
				onChange();
			}}
			data-testid="approval-deadline"
		/>
		<span class="text-[10px] text-surface-500">{m.approvalDeadlineHint()}</span>
	</label>

	<label class="flex items-start gap-2 text-xs">
		<input
			type="checkbox"
			class="checkbox mt-0.5"
			bind:checked={config.lock_on_accept}
			onchange={onChange}
		/>
		{m.approvalLock()}
	</label>

	<p class="text-[10px] text-surface-500 leading-relaxed">
		<i class="fa-solid fa-user-shield mr-1"></i>{m.approvalRightsHint()}
	</p>
</div>
