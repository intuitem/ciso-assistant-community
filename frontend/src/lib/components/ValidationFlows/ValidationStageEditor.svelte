<script lang="ts">
	import { page } from '$app/state';
	import AutocompleteSelect from '#lib/components/Forms/AutocompleteSelect.svelte';
	import { m } from '#paraglide/messages.js';
	import { defaults, superForm, type SuperForm } from 'sveltekit-superforms';
	import { zod4 as zod } from 'sveltekit-superforms/adapters';
	import { untrack } from 'svelte';
	import { z } from 'zod';
	import type { ValidationStageInput } from '#lib/utils/validationFlows.js';

	interface Props {
		stage: ValidationStageInput;
		onChange: (stage: ValidationStageInput) => void;
		/** A workflow's author is not its requester, so can name themselves. */
		allowSelf?: boolean;
		alwaysShowMode?: boolean;
		portalDropdown?: boolean;
	}

	let {
		stage,
		onChange,
		allowSelf = false,
		alwaysShowMode = false,
		portalDropdown = false
	}: Props = $props();

	// Optional each: a stage needs an approver of either kind.
	const schema = z.object({
		users: z.array(z.string()).optional(),
		teams: z.array(z.string()).optional()
	});
	const ids = (key: 'user' | 'team') =>
		untrack(() => stage.approvers.map((approver) => approver[key]).filter(Boolean)) as string[];
	// Input ids derive from field names, and must differ from one stage to the next.
	const uid = $props.id();
	// The pickers need a form of their own: the flow's form holds one list for both.
	const form = superForm(defaults({ users: ids('user'), teams: ids('team') }, zod(schema)), {
		id: `validation-stage-${uid}`,
		dataType: 'json',
		taintedMessage: false,
		SPA: true,
		validators: zod(schema)
	}) as unknown as SuperForm<Record<string, unknown>>;
	const { form: picked } = form;

	const userEndpoint = $derived(
		allowSelf || page.data?.settings?.allow_self_validation
			? 'users?is_approver=true'
			: 'users?is_approver=true&exclude_current=true'
	);

	$effect(() => {
		const approvers = [
			...((($picked.users as string[]) ?? []).map((user) => ({ user, team: null })) ?? []),
			...((($picked.teams as string[]) ?? []).map((team) => ({ user: null, team })) ?? [])
		];
		untrack(() => {
			if (JSON.stringify(approvers) !== JSON.stringify(stage.approvers)) {
				onChange({ ...stage, approvers });
			}
		});
	});
</script>

<AutocompleteSelect
	{form}
	multiple
	{portalDropdown}
	optionsEndpoint={userEndpoint}
	optionsLabelField="email"
	field="stage_{uid}_users"
	valuePath="users"
	label={m.approvers()}
	helpText={m.validationApproverHelpText()}
/>
<AutocompleteSelect
	{form}
	multiple
	{portalDropdown}
	optionsEndpoint="teams"
	field="stage_{uid}_teams"
	valuePath="teams"
	label={m.approverTeams()}
	helpText={m.approverTeamsHelpText()}
/>
{#if alwaysShowMode || stage.approvers.length > 1}
	<fieldset class="flex flex-wrap gap-4 text-sm">
		<legend class="sr-only">{m.validationStageMode()}</legend>
		{#each [['any', m.validationStageModeAny()], ['all', m.validationStageModeAll()]] as [mode, label]}
			<label class="flex items-center gap-2">
				<input
					type="radio"
					class="radio"
					name="stage-mode-{uid}"
					checked={stage.mode === mode}
					onchange={() => onChange({ ...stage, mode: mode as 'any' | 'all' })}
				/>
				{label}
			</label>
		{/each}
	</fieldset>
{/if}
