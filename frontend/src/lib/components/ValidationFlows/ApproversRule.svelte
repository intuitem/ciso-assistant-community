<script lang="ts" module>
	import type { ValidationStageInput } from '#lib/utils/validationFlows.js';

	export interface ApproversRuleInput {
		domain?: string | null;
		stages: ValidationStageInput[];
	}
</script>

<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import { untrack } from 'svelte';
	import { defaults, superForm } from 'sveltekit-superforms';
	import { zod4 as zod } from 'sveltekit-superforms/adapters';
	import { z } from 'zod';
	import FolderTreeSelect from '#lib/components/Forms/FolderTreeSelect.svelte';
	import ValidationStagesField from './ValidationStagesField.svelte';

	interface Props {
		rule: ApproversRuleInput;
		/** For the domain picked here, rather than for all of them. */
		perDomain?: boolean;
		onChange: (rule: ApproversRuleInput) => void;
	}

	let { rule, perDomain = false, onChange }: Props = $props();

	// The pickers need a form, one per rule.
	const uid = $props.id();
	const schema = z.object({ domain: z.string().nullable(), stages: z.array(z.any()) });
	const form = superForm(
		defaults(
			untrack(() => ({
				domain: rule.domain ?? null,
				stages: $state.snapshot(rule.stages) as any[]
			})),
			zod(schema)
		),
		{ id: `approvers-${uid}`, SPA: true, dataType: 'json', taintedMessage: false }
	);
	const { form: formData } = form;

	$effect(() => {
		const next = { domain: $formData.domain, stages: $formData.stages };
		untrack(() => onChange(next));
	});
</script>

{#if perDomain}
	<FolderTreeSelect
		{form}
		field="domain"
		label={m.domain()}
		contentTypes={['DO']}
		writePermission={null}
	/>
{/if}
<ValidationStagesField {form} allowSelf />
