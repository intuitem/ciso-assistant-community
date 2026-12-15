<script lang="ts">
	import { formatDate } from '#lib/utils/datetime.js';
	import { getLocale } from '#paraglide/runtime.js';
	import { m } from '#paraglide/messages.js';

	interface Props {
		object: Record<string, any>;
	}

	let { object }: Props = $props();

	const dependency = $derived(object.default_dependency ?? 0);
	const penetration = $derived(object.default_penetration ?? 0);
	const maturity = $derived(object.default_maturity ?? 1);
	const trust = $derived(object.default_trust ?? 1);

	const format = (value: number) => Number(value.toFixed(2)).toString();
	const criticality = $derived(
		maturity * trust === 0 ? 0 : (dependency * penetration) / (maturity * trust)
	);

	const lastChange = $derived(object.ebios_criteria_last_change);
	// The model defaults (0, 0, 1, 1) with no history mean never rated.
	const rated = $derived(
		!!lastChange || dependency !== 0 || penetration !== 0 || maturity !== 1 || trust !== 1
	);
	// Shown once on the tier line when both come from the same response.
	const sameAsTier = $derived(
		!!lastChange?.response && lastChange.response.id === object.tier_response?.id
	);
</script>

{#if rated}
	<div
		class="flex flex-col gap-2 border-t border-surface-200-800 pt-3"
		data-testid="ebios-criticality"
	>
		<span class="text-xs font-semibold uppercase tracking-wider text-surface-500"
			>{m.ebiosRmDefaults()}</span
		>
		<div class="flex flex-wrap items-center gap-3">
			<span
				class="chip text-base px-3 py-0.5 rounded-base preset-filled"
				data-testid="ebios-criticality-value">{format(criticality)}</span
			>
			<span class="text-sm text-surface-600-400" data-testid="ebios-criticality-formula">
				({m.dependency()}
				<strong>{dependency}</strong>
				× {m.penetration()}
				<strong>{penetration}</strong>) ÷ ({m.maturity()}
				<strong>{maturity}</strong>
				× {m.trust()}
				<strong>{trust}</strong>)
			</span>
		</div>
		{#if lastChange?.set_at && !sameAsTier}
			<span class="text-sm text-surface-600-400">
				{m.ebiosCriteriaChangedOn({
					date: formatDate(new Date(lastChange.set_at), false, getLocale())
				})}
				{#if lastChange.response}
					·
					<a class="anchor" href={`/quick-form-responses/${lastChange.response.id}`}
						>{lastChange.response.ref_id || m.tierAssessment()}</a
					>
				{/if}
			</span>
		{/if}
	</div>
{/if}
