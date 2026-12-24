<script lang="ts">
	// A value typed on the metric's page: no modal. Enter saves. A metric
	// with a frequency records the value for a period, defaulting to the
	// current one; a second value for the period replaces the first.
	import { m } from '#paraglide/messages.js';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import { formatMetricNumber, hasPeriods, periodLabel, periodStart } from '#lib/utils/metrics.js';
	import { safeTranslate } from '#lib/utils/i18n.js';

	interface Props {
		metricInstance: any;
		/** The metric's values, newest first: what the chosen period already holds. */
		samples?: any[];
		onSaved?: () => void | Promise<void>;
		/** A day (YYYY-MM-DD) inside the period to propose instead of today's:
		 * the page was opened to record that period. */
		initialPeriodDay?: string | null;
	}
	let { metricInstance, samples = [], onSaved, initialPeriodDay = null }: Props = $props();

	const toastStore = getToastStore();
	const definition = $derived(metricInstance?.metric_definition);
	const isQualitative = $derived(definition?.category === 'qualitative');
	const frequency = $derived(metricInstance?.collection_frequency_value);
	const byPeriod = $derived(hasPeriods(frequency));
	const unitName = $derived(definition?.unit?.name ?? '');
	const unitSymbol = $derived(
		unitName === 'percentage' ? '%' : ['score', 'count'].includes(unitName) ? '' : unitName
	);
	const levels = $derived<Array<{ name: string }>>(
		Array.isArray(definition?.choices_definition) ? definition.choices_definition : []
	);

	let value = $state('');
	let choice = $state('');
	let observation = $state('');
	// Any day inside the period names it; the label shows which.
	const today = new Date().toISOString().slice(0, 10);
	// A past day asked for by the page wins over today; anything else is ignored.
	let periodDay = $state(
		initialPeriodDay && /^\d{4}-\d{2}-\d{2}$/.test(initialPeriodDay) && initialPeriodDay <= today
			? initialPeriodDay
			: today
	);
	let saving = $state(false);
	let error = $state('');
	// An empty or unparsable date names no period: nothing is derived, and
	// the save asks for one.
	const period = $derived.by(() => {
		if (!byPeriod || !periodDay) return null;
		const noon = new Date(`${periodDay}T12:00:00Z`);
		return Number.isNaN(noon.getTime()) ? null : periodStart(noon, frequency);
	});
	const label = $derived(period ? periodLabel(period, frequency) : '');

	// What the chosen period holds today, so replacing it is a conscious act
	// and a missing period is visibly missing.
	const existing = $derived.by(() => {
		if (!period) return null;
		const key = period.toISOString();
		return (
			samples.find((s) => s?.period_start && new Date(s.period_start).toISOString() === key) ?? null
		);
	});
	const existingShown = $derived.by(() => {
		if (!existing) return '';
		const value = typeof existing.value === 'string' ? JSON.parse(existing.value) : existing.value;
		if (isQualitative) {
			const index = Number(value?.choice_index);
			return levels[index - 1]?.name ?? String(value?.choice_index ?? '');
		}
		const shown = formatMetricNumber(value?.result, definition);
		return unitSymbol ? `${shown} ${unitSymbol}` : shown;
	});
	// The day the period was first recorded: a correction keeps it, and the
	// timestamp is only a day inside the period.
	const existingDate = $derived(
		existing ? new Date(existing.created_at ?? existing.timestamp).toLocaleDateString() : ''
	);

	// The range this metric's value usually falls in for the chosen period,
	// from the periods before it. A value outside it is saved all the same:
	// this is the moment to catch a typo, or to say why in the observation.
	const periodKey = $derived(period ? period.toISOString().slice(0, 10) : '');
	let usual = $state<{ low: number; high: number } | null>(null);
	$effect(() => {
		const id = metricInstance?.id;
		const key = periodKey;
		usual = null;
		if (!id || !key || isQualitative) return;
		const asked = new AbortController();
		fetch(`/fe-api/metrology/usual-range/${id}?period=${key}`, { signal: asked.signal })
			.then((res) => (res.ok ? res.json() : null))
			.then((data) => {
				if (!asked.signal.aborted) usual = data?.range ?? null;
			})
			// No range, no hint: recording never depends on it.
			.catch(() => {});
		return () => asked.abort();
	});
	// Judged once the typing pauses: the 9 of 91 is not a value yet.
	const TYPING_PAUSE_MS = 500;
	let settled = $state('');
	$effect(() => {
		const typed = String(value ?? '');
		if (!typed) {
			settled = '';
			return;
		}
		const pause = setTimeout(() => (settled = typed), TYPING_PAUSE_MS);
		return () => clearTimeout(pause);
	});
	const unusual = $derived.by(() => {
		if (!usual || isQualitative) return '';
		const typed = parseFloat(settled);
		if (Number.isNaN(typed) || (typed >= usual.low && typed <= usual.high)) return '';
		const high = formatMetricNumber(usual.high, definition);
		return m.outsideUsualRangeCheck({
			low: formatMetricNumber(usual.low, definition),
			high: unitSymbol ? `${high} ${unitSymbol}` : high
		});
	});

	async function save() {
		// One request at a time: a second Enter must not race the first.
		if (saving) return;
		error = '';
		if (byPeriod && !period) {
			error = m.forPeriod();
			return;
		}
		// The value is dated on the picked day; today's keeps the current time
		// (a later hour would be refused as future).
		const today = new Date().toISOString().slice(0, 10);
		const timestamp =
			byPeriod && periodDay !== today ? new Date(`${periodDay}T12:00:00Z`) : new Date();
		const body: Record<string, unknown> = {
			metric_instance: metricInstance.id,
			timestamp: timestamp.toISOString(),
			observation: observation || null
		};
		if (isQualitative) {
			const index = parseInt(choice);
			if (Number.isNaN(index)) return;
			body.value = { choice_index: index };
		} else {
			const n = parseFloat(value);
			if (Number.isNaN(n)) return;
			body.value = { result: n };
		}
		if (period) body.period_start = period.toISOString();
		saving = true;
		try {
			const res = await fetch('/fe-api/metrology/record-value', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify(body)
			});
			if (!res.ok) {
				const data = await res.json().catch(() => ({}));
				const first = Object.values(data)[0];
				error = Array.isArray(first) ? safeTranslate(String(first[0])) : m.valueNotSaved();
				return;
			}
			toastStore.trigger({ message: m.valueSaved(), background: 'preset-filled-success-500' });
			value = '';
			choice = '';
			observation = '';
		} catch {
			error = m.valueNotSaved();
			return;
		} finally {
			saving = false;
		}
		// Saved: a refresh that fails is the page's problem, not the value's.
		try {
			await onSaved?.();
		} catch {
			/* the page reloads on its own next navigation */
		}
	}

	function onKeydown(event: KeyboardEvent) {
		if (event.key === 'Enter') {
			event.preventDefault();
			save();
		}
	}
</script>

<div
	class="card p-4 bg-primary-50 dark:bg-primary-950 border border-primary-200 dark:border-primary-800 shadow-sm flex flex-wrap items-end gap-3"
	data-testid="record-value-strip"
>
	<div class="flex flex-col gap-1 w-44">
		<label class="text-sm font-semibold" for="record-value">{m.recordAValue()}</label>
		{#if isQualitative}
			<select id="record-value" class="select" bind:value={choice} onkeydown={onKeydown}>
				<option value="">-- {m.select()} --</option>
				{#each levels as level, index (index)}
					<option value={String(index + 1)}>{index + 1}. {level.name}</option>
				{/each}
			</select>
		{:else}
			<div class="relative">
				<input
					id="record-value"
					type="number"
					step="any"
					class="input pr-10 font-semibold"
					bind:value
					onkeydown={onKeydown}
					data-testid="record-value-input"
				/>
				{#if unitSymbol}
					<span class="absolute right-3 top-1/2 -translate-y-1/2 text-sm text-surface-500"
						>{unitSymbol}</span
					>
				{/if}
			</div>
		{/if}
	</div>
	{#if byPeriod}
		<div class="flex flex-col gap-1 w-48">
			<label class="text-sm font-semibold" for="record-period">{m.forPeriod()} · {label}</label>
			<input
				id="record-period"
				type="date"
				class="input"
				bind:value={periodDay}
				max={new Date().toISOString().slice(0, 10)}
			/>
		</div>
	{/if}
	<div class="flex flex-col gap-1 flex-1 min-w-48">
		<label class="text-sm font-semibold" for="record-observation">{m.observation()}</label>
		<input id="record-observation" class="input" bind:value={observation} onkeydown={onKeydown} />
	</div>
	<button
		type="button"
		class="btn preset-filled-primary-500"
		onclick={save}
		disabled={saving}
		data-testid="record-value-save"
	>
		<i class="fa-solid {saving ? 'fa-spinner fa-spin' : 'fa-check'} mr-2" aria-hidden="true"
		></i>{m.save()}
	</button>
	{#if byPeriod && period}
		<p class="w-full text-xs text-surface-500 m-0" data-testid="record-value-existing">
			{#if existing}
				{m.periodHasValue({ period: label, value: existingShown, date: existingDate })}
			{:else}
				{m.periodHasNoValue({ period: label })}
			{/if}
		</p>
	{/if}
	<div class="w-full empty:hidden" role="status">
		{#if unusual}
			<p class="text-sm m-0 text-amber-700 dark:text-amber-400" data-testid="record-value-unusual">
				<i class="fa-solid fa-triangle-exclamation mr-1" aria-hidden="true"></i>{unusual}
			</p>
		{/if}
	</div>
	{#if error}
		<p class="w-full text-xs text-error-500 m-0" role="alert">{error}</p>
	{/if}
</div>
