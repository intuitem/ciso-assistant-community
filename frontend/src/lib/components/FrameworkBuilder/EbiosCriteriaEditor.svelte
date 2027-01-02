<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import type { OutcomeRule } from './builder-state';

	type Entry = { target: string; config: Record<string, any> };

	interface Props {
		value: Entry[];
		rules: OutcomeRule[];
		/** Model of the form's subject question, e.g. "entity"; null without one. */
		subjectModel: string | null;
		onupdate: (value: Entry[]) => void;
	}

	let { value, rules, subjectModel, onupdate }: Props = $props();

	const TARGET = 'entity.ebios_criteria';
	const CRITERIA = [
		{ key: 'dependency', label: m.dependency, range: '0-4' },
		{ key: 'penetration', label: m.penetration, range: '0-4' },
		{ key: 'maturity', label: m.maturity, range: '1-4' },
		{ key: 'trust', label: m.trust, range: '1-4' }
	];

	const entry = $derived((value ?? []).find((e) => e?.target === TARGET));
	const config = $derived<Record<string, string>>(entry?.config ?? {});
	const numericRules = $derived(rules.filter((r) => r.kind === 'number'));
	const isNumber = (ref: string) => numericRules.some((r) => r.ref_id === ref);
	const forVendors = $derived(subjectModel === 'entity');

	const ruleLabel = (rule: OutcomeRule) =>
		(rule as OutcomeRule & { label?: string }).label || rule.annotation || rule.ref_id;

	// The criteria entry replaced, any other target's entry left as it is.
	function write(next: Record<string, string> | null) {
		const others = (value ?? []).filter((e) => e?.target !== TARGET);
		onupdate(next === null ? others : [...others, { target: TARGET, config: next }]);
	}

	// Starts from the number rules named after a criterion.
	function enable(on: boolean) {
		if (!on) return write(null);
		write(Object.fromEntries(CRITERIA.filter((c) => isNumber(c.key)).map((c) => [c.key, c.key])));
	}

	function pick(criterion: string, rule: string) {
		const { [criterion]: _, ...rest } = config;
		write(rule ? { ...rest, [criterion]: rule } : rest);
	}
</script>

<div class="flex flex-col gap-2" data-testid="on-accept-ebios-criteria">
	<label class="flex items-center gap-2 text-sm">
		<input
			type="checkbox"
			class="checkbox"
			checked={!!entry}
			disabled={!entry && !forVendors}
			onchange={(e) => enable(e.currentTarget.checked)}
			data-testid="on-accept-ebios-criteria-toggle"
		/>
		{m.onAcceptSetEntityEbiosCriteria()}
	</label>
	{#if (entry && !forVendors) || (!entry && subjectModel === 'solution')}
		<p class="pl-6 text-xs text-surface-500">{m.onAcceptEbiosCriteriaNeedsVendor()}</p>
	{/if}

	{#if entry}
		<div class="flex flex-col gap-2 pl-6">
			{#each CRITERIA as criterion (criterion.key)}
				{@const current = config[criterion.key] ?? ''}
				<div class="flex flex-wrap items-center gap-2 text-sm">
					<label class="w-28" for={`ebios-criterion-${criterion.key}`}>{criterion.label()}</label>
					<select
						id={`ebios-criterion-${criterion.key}`}
						class="select text-sm w-56"
						value={current}
						onchange={(e) => pick(criterion.key, e.currentTarget.value)}
						data-testid="on-accept-ebios-criterion-select"
					>
						<option value="">{m.onAcceptEbiosCriterionNotWritten()}</option>
						{#each numericRules as rule (rule.ref_id)}
							<option value={rule.ref_id}>{ruleLabel(rule)}</option>
						{/each}
						{#if current && !isNumber(current)}
							<option value={current}>{current}</option>
						{/if}
					</select>
					<span class="text-xs text-surface-500">{criterion.range}</span>
					{#if current && !isNumber(current)}
						<span class="text-xs text-warning-700 dark:text-warning-400"
							><i class="fa-solid fa-triangle-exclamation mr-1"
							></i>{m.mappingOutcomeUnknown()}</span
						>
					{/if}
				</div>
			{/each}
			{#if !numericRules.length}
				<span class="text-xs text-warning-700 dark:text-warning-400"
					>{m.onAcceptEbiosCriteriaNoNumberRule()}</span
				>
			{:else if !Object.keys(config).length}
				<span class="text-xs text-warning-700 dark:text-warning-400">{m.criteriaRequired()}</span>
			{/if}
			<p class="text-xs text-surface-500">{m.onAcceptEbiosCriteriaHelpText()}</p>
		</div>
	{/if}
</div>
