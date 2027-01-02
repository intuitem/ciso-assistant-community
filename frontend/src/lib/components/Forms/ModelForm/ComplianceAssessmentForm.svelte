<script lang="ts">
	import AutocompleteSelect from '../AutocompleteSelect.svelte';
	import { EVIDENCE_OPTIONS_INFO_FIELDS } from '#lib/utils/evidence.js';
	import Select from '../Select.svelte';
	import TextField from '#lib/components/Forms/TextField.svelte';
	import MarkdownField from '#lib/components/Forms/MarkdownField.svelte';
	import type { SuperForm } from 'sveltekit-superforms';
	import type { ModelInfo, CacheLock } from '#lib/utils/types.js';
	import * as m from '#paraglide/messages.js';
	import Checkbox from '../Checkbox.svelte';
	import Dropdown from '#lib/components/Dropdown/Dropdown.svelte';
	import { page } from '$app/state';
	import FrameworkResultSnippet from '#lib/components/Snippets/AutocompleteSelect/FrameworkResultSnippet.svelte';
	import UsedMappingSets from '#lib/components/Mapping/UsedMappingSets.svelte';
	import VisibilityEditor from '#lib/components/ComplianceAssessment/VisibilityEditor.svelte';
	import ScoreScalePicker from '#lib/components/ComplianceAssessment/ScoreScalePicker.svelte';
	import {
		scaleLevels,
		scaleOptions,
		type FrameworkScale,
		type ScaleOption,
		type ScoreScaleValue
	} from '#lib/utils/score-scales.js';
	import { untrack, type ComponentProps } from 'svelte';

	interface Props {
		form: SuperForm<any>;
		model: ModelInfo;
		cacheLocks?: Record<string, CacheLock>;
		formDataCache?: Record<string, any>;
		initialData?: Record<string, any>;
		object?: any;
		context: string;
		// True while the selected framework's settings load: saving then would send the previous one's.
		loading?: boolean;
	}

	let {
		form,
		model = $bindable(),
		cacheLocks = {},
		formDataCache = $bindable({}),
		initialData = {},
		object = {},
		context,
		loading = $bindable(false)
	}: Props = $props();

	const formData = form.form;

	let suggestions = $state(false);

	// The target framework picked for a mapped audit, with the mapping sets it is reached through.
	let mappedFramework = $state<
		{ used_mapping_sets?: ComponentProps<typeof UsedMappingSets>['mappingSets'] }[]
	>([]);

	let implementationGroupsChoices = $state<{ label: string; value: string }[]>([]);

	let defaultImplementationGroups: string[] = $state([]);

	let is_dynamic = $state(false);

	let isLocked = $derived(form.data?.is_locked || object?.is_locked || false);

	let frameworkDefaults = $state<Record<string, any> | null>(null);
	let frameworkHasRequiredEvidence = $state(false);

	let frameworkScoring = $state<FrameworkScale | null>(null);

	// Scoring settings the framework proposes for a new audit (Framework.default_scoring).
	interface DefaultScoring {
		score_calculation_method?: string;
		anchor_na_to_target?: boolean;
		target_score?: number;
		target_score_by_group?: Record<string, number>;
	}
	let defaultScoring = $state<DefaultScoring | null>(null);
	// The target last proposed; it follows the selected groups until the user edits it.
	let proposedTarget: number | null = null;

	// Same rule as Framework.default_scoring_for: the highest selected group target
	// applies. Targets are on the framework scale: proposed on the audit's.
	function defaultTarget(groups: string[] | undefined): number | null {
		const target = defaultScoring?.target_score;
		if (target === undefined || target === null) return null;
		const byGroup = groups?.length
			? Math.max(...groups.map((g) => defaultScoring?.target_score_by_group?.[g] ?? target))
			: target;
		return onAuditScale(byGroup);
	}

	// Same mapping as the backend's rescale_score (two decimals, halves up).
	function onAuditScale(value: number): number {
		const from = [frameworkScoring?.min_score ?? 0, frameworkScoring?.max_score ?? 100];
		const option = scaleChoice?.options.find((o) => o.id === selectedScale);
		if (!option || from[1] === from[0] || (option.min === from[0] && option.max === from[1]))
			return value;
		const ratio = Math.min(1, Math.max(0, (value - from[0]) / (from[1] - from[0])));
		return Math.round((option.min + ratio * (option.max - option.min)) * 100) / 100;
	}

	// The proposed target follows the selected groups and scale until the user edits it.
	$effect(() => {
		const groups = $formData.selected_implementation_groups;
		void selectedScale;
		// A copy on the same framework keeps the baseline's settings (baselineScale is
		// only set then); a copy from another framework follows the framework's defaults.
		if (object?.id || baselineScale || defaultScoring?.target_score == null) return;
		untrack(() => {
			const next = defaultTarget(groups);
			if ($formData.target_score !== proposedTarget || next === proposedTarget) return;
			proposedTarget = next;
			form.form.update((d) => ({ ...d, target_score: next }), { taint: false });
		});
	});

	let baselineScale = $state<ScoreScaleValue | null>(null);
	// The option the user picked; until then the proposed one applies.
	let pickedScale = $state<string | null>(null);

	const SCALE_FIELDS = ['score_scale_preset', 'min_score', 'max_score', 'scores_definition'];
	let scaleDirty = $state(false);

	let organisationScale = $derived(
		(page.data.settings?.organisation_score_scale ?? null) as ScoreScaleValue | null
	);
	let currentScale = $derived<ScoreScaleValue | null>(
		object?.id
			? {
					score_scale_preset: object.score_scale_preset ?? null,
					min_score: object.min_score,
					max_score: object.max_score,
					scores_definition: scaleLevels(object.scores_definition)
				}
			: null
	);
	let scaleChoice = $derived(
		frameworkScoring
			? scaleOptions({
					framework: frameworkScoring,
					organisation: organisationScale,
					baseline: baselineScale,
					current: currentScale
				})
			: null
	);
	let selectedScale = $derived(
		pickedScale && scaleChoice?.options.some((o) => o.id === pickedScale)
			? pickedScale
			: (scaleChoice?.selected ?? '')
	);

	const formErrors = form.errors;
	let rescalePanel = $state<HTMLElement | null>(null);
	let rescaleConfirmButton = $state<HTMLButtonElement | null>(null);
	const formMessage = form.message;
	interface RescaleImpact {
		from?: [number, number];
		to?: [number, number];
		scored?: number;
		scores?: number;
		documentation_scores?: number;
		target?: [number, number];
	}
	let rescaleImpact = $derived.by((): RescaleImpact | null => {
		const pending = ($formErrors as Record<string, string[] | undefined>)?.confirm_rescale?.length;
		if (!pending) return null;
		return (
			($formMessage as { data?: { rescale_impact?: RescaleImpact } } | undefined)?.data
				?.rescale_impact ?? {}
		);
	});

	$effect(() => {
		if (!rescaleImpact || !rescalePanel) return;
		rescalePanel.scrollIntoView({ block: 'center' });
		rescaleConfirmButton?.focus();
	});

	// The confirmation is single-use: whatever the outcome of the submission it
	// was sent with, the next one has to be confirmed again.
	const submitting = form.submitting;
	let wasSubmitting = false;
	$effect(() => {
		const busy = $submitting;
		untrack(() => {
			if (wasSubmitting && !busy && $formData.confirm_rescale) {
				form.form.update((d) => ({ ...d, confirm_rescale: false }), { taint: false });
			}
			wasSubmitting = busy;
		});
	});

	const SCALE_ERROR_FIELDS = [...SCALE_FIELDS, 'target_score'];
	// Array fields nest their errors as { _errors, [index]: {...} }.
	function errorMessages(value: unknown): string[] {
		if (typeof value === 'string') return [value];
		if (Array.isArray(value)) return value.flatMap(errorMessages);
		if (value && typeof value === 'object') return Object.values(value).flatMap(errorMessages);
		return [];
	}
	let scaleErrors = $derived([
		...new Set(
			SCALE_ERROR_FIELDS.flatMap((f) =>
				errorMessages(($formErrors as Record<string, unknown>)?.[f])
			)
		)
	]);

	function confirmRescale() {
		form.form.update((d) => ({ ...d, confirm_rescale: true }), { taint: false });
		form.submit();
	}

	function dismissRescale() {
		const saveButton = rescalePanel
			?.closest('form')
			?.querySelector<HTMLButtonElement>('[data-testid="save-button"]');
		form.errors.update((e) => ({ ...e, confirm_rescale: undefined }));
		saveButton?.focus();
	}

	// null lets the backend copy the framework's scale.
	function writeScale(value: ScoreScaleValue | null, taint = true) {
		form.form.update(
			(d) => ({
				...d,
				confirm_rescale: false,
				score_scale_preset: value?.score_scale_preset ?? null,
				min_score: value?.min_score ?? null,
				max_score: value?.max_score ?? null,
				scores_definition: value?.scores_definition ?? null
			}),
			{ taint }
		);
	}

	function onScaleSelect(option: ScaleOption) {
		pickedScale = option.id;
		scaleDirty = true;
		writeScale(option.value);
	}

	// New audit: the proposed option is sent explicitly, because the backend
	// never applies the organisation scale on its own.
	$effect(() => {
		if (object?.id || !scaleChoice || pickedScale) return;
		const proposed = scaleChoice.options.find((o) => o.id === scaleChoice.selected);
		untrack(() => writeScale(proposed?.value ?? null, false));
	});

	// Edit: the scale is resent as stored until the user picks another one. Left
	// out, the form library would fill it with nulls, which the backend reads as
	// "use the framework's scale".
	$effect(() => {
		if (!object?.id || scaleDirty) return;
		untrack(() =>
			form.form.update(
				(d) => ({
					...d,
					score_scale_preset: object.score_scale_preset ?? null,
					min_score: object.min_score ?? null,
					max_score: object.max_score ?? null,
					scores_definition:
						object.scores_definition == null ? null : scaleLevels(object.scores_definition)
				}),
				{ taint: false }
			)
		);
	});

	let scoringEnabled = $derived(
		($formData.field_visibility?.score ?? frameworkDefaults?.score)?.auditor !== 'hidden'
	);

	let frameworkRequest = 0;

	// Copies propose the baseline audit's scale and scoring settings when it is on
	// the same framework; otherwise the framework's defaults apply.
	async function loadBaselineScale(frameworkId: string, request: number) {
		if (!initialData.baseline) return;
		// The audit detail URL is a page (HTML); global-score is its JSON scale summary.
		const baseline = await fetch(`/compliance-assessments/${initialData.baseline}/global-score`)
			.then((r) => (r.ok ? r.json() : null))
			.catch(() => null);
		if (request !== frameworkRequest || baseline?.framework !== frameworkId) return;
		baselineScale = {
			score_scale_preset: baseline.score_scale_preset ?? null,
			min_score: baseline.min_score,
			max_score: baseline.max_score,
			// A preset's labels come from the catalog.
			scores_definition: baseline.score_scale_preset ? [] : scaleLevels(baseline.scores_definition)
		};
		form.form.update(
			(d) => ({
				...d,
				score_calculation_method: baseline.score_calculation_method,
				anchor_na_to_target: baseline.anchor_na_to_target,
				target_score: baseline.target_score
			}),
			{ taint: false }
		);
	}

	// Staircase rules' levels, lowest first: a target level brings those below it,
	// as the backend does (core/staircase.py expand_scope).
	let staircaseLevels = $state<string[][]>([]);
	function withLowerLevels(selected: string[]): string[] {
		if (!staircaseLevels.length) return selected ?? [];
		const next = [...(selected ?? [])];
		for (const levels of staircaseLevels) {
			const top = Math.max(-1, ...next.map((g) => levels.indexOf(g)));
			if (top < 1) continue;
			for (const level of levels.slice(0, top)) if (!next.includes(level)) next.push(level);
		}
		const order = implementationGroupsChoices.map((c) => c.value);
		return next.sort((a, b) => order.indexOf(a) - order.indexOf(b));
	}

	async function handleFrameworkChange(id: string) {
		const request = ++frameworkRequest;
		if (!object?.id) {
			pickedScale = null;
			baselineScale = null;
		}
		loading = Boolean(id);
		if (!id) {
			frameworkScoring = null;
			frameworkHasRequiredEvidence = false;
		}
		if (id) {
			await fetch(`/frameworks/${id}`)
				.then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
				.then(async (r) => {
					if (request !== frameworkRequest) return;
					is_dynamic = r['is_dynamic'] || false;
					const implementation_groups = r['implementation_groups_definition'] || [];
					staircaseLevels = (r['outcomes_definition'] || [])
						.filter(
							(rule: Record<string, any>) =>
								rule?.kind === 'staircase' && Array.isArray(rule.staircase_levels)
						)
						.map((rule: Record<string, any>) => rule.staircase_levels.map(String));
					implementationGroupsChoices = implementation_groups.map((group) => ({
						label: group.name,
						value: group.ref_id
					}));
					suggestions = r['reference_controls'].length > 0;

					frameworkDefaults = r['effective_field_visibility'] ?? null;
					frameworkHasRequiredEvidence = r['has_required_evidence'] ?? false;
					defaultScoring = r['default_scoring'] ?? null;

					frameworkScoring = {
						min_score: r['min_score'],
						max_score: r['max_score'],
						scores_definition: r['scores_definition'],
						is_scale_bound: r['is_scale_bound']
					};

					defaultImplementationGroups = withLowerLevels(
						implementation_groups
							.filter((group) => group.default_selected)
							.map((group) => group.ref_id)
					);

					if (!object.id) {
						proposedTarget = defaultTarget(defaultImplementationGroups);
						// A copy on the same framework then takes the baseline's settings
						// (loadBaselineScale).
						form.form.update((currentData) => ({
							...currentData,
							selected_implementation_groups: defaultImplementationGroups,
							score_calculation_method:
								defaultScoring?.score_calculation_method ?? currentData.score_calculation_method,
							anchor_na_to_target: defaultScoring?.anchor_na_to_target ?? false,
							target_score: proposedTarget
						}));
						await loadBaselineScale(id, request);
					}
				})
				.catch((error) => {
					console.error('Failed to load the framework settings', error);
					if (request !== frameworkRequest || object?.id) return;
					// Nothing of the previous framework may be saved: the backend applies its defaults.
					frameworkScoring = null;
					defaultScoring = null;
					implementationGroupsChoices = [];
					writeScale(null, false);
					form.form.update((d) => ({
						...d,
						selected_implementation_groups: [],
						score_calculation_method: 'average',
						anchor_na_to_target: false,
						target_score: null
					}));
				})
				.finally(() => {
					if (request === frameworkRequest) loading = false;
				});
		}
	}
</script>

{#if (context === 'fromBaseline' || context === 'clone') && initialData.baseline}
	<AutocompleteSelect
		{form}
		field="baseline"
		cacheLock={cacheLocks['baseline']}
		bind:cachedValue={formDataCache['baseline']}
		label={m.baseline()}
		optionsEndpoint="compliance-assessments"
		hidden
	/>
	<Checkbox
		{form}
		field="reset_status"
		label={m.resetStatus()}
		helpText={m.resetStatusHelpText()}
		cacheLock={cacheLocks['reset_status']}
		bind:cachedValue={formDataCache['reset_status']}
	/>
{/if}
{#if initialData.ebios_rm_studies}
	<AutocompleteSelect
		{form}
		field="ebios_rm_studies"
		multiple
		cacheLock={cacheLocks['ebios_rm_studies']}
		bind:cachedValue={formDataCache['ebios_rm_studies']}
		label={m.ebiosRmStudies()}
		hidden
	/>
{/if}
{#if context === 'fromBaseline' && initialData.baseline}
	<AutocompleteSelect
		{form}
		disabled={object.id}
		optionsEndpoint="compliance-assessments/{page.params.id}/frameworks"
		advancedLookup={false}
		field="framework"
		cacheLock={cacheLocks['framework']}
		optionsLabelField="str"
		optionsValueField="id"
		bind:cachedValue={formDataCache['framework']}
		bind:cachedOptions={mappedFramework}
		label={m.targetFramework()}
		onChange={async (e) => handleFrameworkChange(e)}
		mount={async (e) => handleFrameworkChange(e)}
		additionalMultiselectOptions={{
			liOptionClass: 'flex items-center w-full border-t-8 border-b-8 border-transparent'
		}}
		includeAllOptionFields
	>
		{#snippet optionSnippet(option: Record)}
			<FrameworkResultSnippet {option} />
		{/snippet}
	</AutocompleteSelect>
	<UsedMappingSets mappingSets={mappedFramework[0]?.used_mapping_sets} />
{:else}
	<AutocompleteSelect
		{form}
		disabled={object.id || context === 'clone'}
		optionsEndpoint="frameworks"
		optionsDetailedUrlParameters={context === 'fromBaseline'
			? [['baseline', initialData.baseline]]
			: []}
		field="framework"
		cacheLock={cacheLocks['framework']}
		bind:cachedValue={formDataCache['framework']}
		label={context === 'clone' ? m.framework() : m.targetFramework()}
		onChange={async (e) => handleFrameworkChange(e)}
		mount={async (e) => handleFrameworkChange(e)}
	/>
{/if}
{#if implementationGroupsChoices.length > 0}
	<AutocompleteSelect
		multiple
		translateOptions={false}
		{form}
		options={implementationGroupsChoices}
		field="selected_implementation_groups"
		cacheLock={cacheLocks['selected_implementation_groups']}
		bind:cachedValue={formDataCache['selected_implementation_groups']}
		label={m.selectedImplementationGroups()}
		helpText={is_dynamic
			? m.selectedImplementationGroupsDynamicHelpText()
			: staircaseLevels.length
				? m.staircaseLowerLevelsHelpText()
				: undefined}
		onChange={(value) => {
			const next = withLowerLevels(value);
			if (next.join() !== (value ?? []).join())
				form.form.update((d) => ({ ...d, selected_implementation_groups: next }));
		}}
	/>
{/if}
<TextField
	{form}
	field="version"
	label={m.version()}
	helpText={m.versionHelpText()}
	cacheLock={cacheLocks['version']}
	bind:cachedValue={formDataCache['version']}
/>
<Select
	{form}
	options={model.selectOptions['status']}
	field="status"
	label={m.status()}
	cacheLock={cacheLocks['status']}
	bind:cachedValue={formDataCache['status']}
/>
<TextField
	type="date"
	{form}
	field="eta"
	label={m.eta()}
	helpText={m.etaHelpText()}
	cacheLock={cacheLocks['eta']}
	bind:cachedValue={formDataCache['eta']}
/>
{#if scaleErrors.length && !rescaleImpact}
	<div
		class="flex gap-2 rounded-md border border-error-500 bg-error-50-950 px-3 py-2 text-sm"
		role="alert"
		data-testid="score-scale-errors"
	>
		<i class="fa-solid fa-circle-exclamation mt-0.5"></i>
		<ul>
			{#each scaleErrors as error (error)}
				<li>{error}</li>
			{/each}
		</ul>
	</div>
{/if}
{#if rescaleImpact}
	<div
		bind:this={rescalePanel}
		class="space-y-2 rounded-md border border-warning-500 bg-warning-50-950 px-3 py-2 text-sm"
		role="alertdialog"
		aria-labelledby="score-rescale-title"
		data-testid="score-rescale-confirmation"
	>
		<p id="score-rescale-title" class="flex gap-2 font-medium">
			<i class="fa-solid fa-triangle-exclamation mt-0.5"></i>
			{rescaleImpact.from && rescaleImpact.to
				? m.scoreScaleConfirmTitle({
						from: rescaleImpact.from.join('–'),
						to: rescaleImpact.to.join('–')
					})
				: m.scoreScaleConfirmTitleGeneric()}
		</p>
		<ul class="list-disc pl-8 text-xs">
			{#if rescaleImpact.scored}
				<li>{m.scoreScaleConfirmScored({ count: rescaleImpact.scored })}</li>
			{/if}
			{#if rescaleImpact.scores}
				<li>{m.scoreScaleConfirmScores({ count: rescaleImpact.scores })}</li>
			{/if}
			{#if rescaleImpact.documentation_scores}
				<li>
					{m.scoreScaleConfirmDocScores({ count: rescaleImpact.documentation_scores })}
				</li>
			{/if}
			{#if rescaleImpact.target}
				<li>
					{m.scoreScaleConfirmTarget({
						from: rescaleImpact.target[0],
						to: rescaleImpact.target[1]
					})}
				</li>
			{/if}
		</ul>
		<p class="text-xs text-surface-600-400">{m.scoreScaleConfirmIrreversible()}</p>
		{#if rescaleImpact.scored}
			<p class="text-xs text-surface-600-400">{m.scoreScaleConfirmHistory()}</p>
		{/if}
		<div class="flex gap-2">
			<button
				type="button"
				class="btn btn-sm preset-filled-warning-500"
				onclick={confirmRescale}
				bind:this={rescaleConfirmButton}
				data-testid="score-rescale-confirm">{m.scoreScaleConfirmSave()}</button
			>
			<button type="button" class="btn btn-sm preset-tonal-surface" onclick={dismissRescale}
				>{m.cancel()}</button
			>
		</div>
	</div>
{/if}
<Dropdown open={false} style="hover:text-primary-700" icon="fa-solid fa-list" header={m.more()}>
	<div class="space-y-4">
		{#if context === 'create' && suggestions}
			<Checkbox
				{form}
				field="create_applied_controls_from_suggestions"
				label={m.suggestControls()}
				helpText={m.createAppliedControlsFromSuggestionsHelpText()}
				cacheLock={cacheLocks['create_applied_controls_from_suggestions']}
				bind:cachedValue={formDataCache['create_applied_controls_from_suggestions']}
			/>
		{/if}
		<!-- Visibility editor renders for both create and edit. On create, pills
		     fall back to the framework's `effective_field_visibility` (served by
		     the backend), so what the user sees always matches what the backend
		     will save when no explicit override is provided. -->
		<VisibilityEditor
			value={$formData.field_visibility}
			onChange={(next) => form.form.update((d) => ({ ...d, field_visibility: next }))}
			disabled={object?.is_locked}
			{frameworkDefaults}
			evidenceRequired={frameworkHasRequiredEvidence}
		/>

		{#if scaleChoice}
			<ScoreScalePicker
				options={scaleChoice.options}
				selected={selectedScale}
				onSelect={onScaleSelect}
				isScaleBound={frameworkScoring?.is_scale_bound}
				currentRange={object?.id
					? { min: object.min_score, max: object.max_score }
					: baselineScale
						? { min: baselineScale.min_score, max: baselineScale.max_score }
						: null}
				{scoringEnabled}
			/>
		{/if}

		{#if scoringEnabled}
			<!-- On create (copies too) the method and target follow the framework or the
			     baseline: restoring a value cached by an earlier modal would override them. -->
			<Select
				{form}
				options={model.selectOptions['score_calculation_method']}
				field="score_calculation_method"
				label={m.scoreCalculationMethod()}
				helpText={m.scoreCalculationMethodHelpText()}
				cacheLock={object?.id ? cacheLocks['score_calculation_method'] : undefined}
				bind:cachedValue={formDataCache['score_calculation_method']}
				disableDoubleDash
			/>
			<TextField
				{form}
				type="number"
				step="any"
				field="target_score"
				label={m.targetScore()}
				helpText={m.targetScoreHelpText()}
				cacheLock={object?.id ? cacheLocks['target_score'] : undefined}
				bind:cachedValue={formDataCache['target_score']}
			/>
			<Checkbox
				{form}
				field="anchor_na_to_target"
				label={m.anchorNaToTarget()}
				helpText={m.anchorNaToTargetHelpText()}
				cacheLock={cacheLocks['anchor_na_to_target']}
				bind:cachedValue={formDataCache['anchor_na_to_target']}
			/>
		{/if}
	</div>
	<AutocompleteSelect
		multiple
		lazy
		{form}
		optionsEndpoint="assets"
		optionsLabelField="auto"
		optionsExtraFields={[['folder', 'str']]}
		optionsInfoFields={{
			fields: [
				{
					field: 'type'
				}
			],
			classes: 'text-blue-500'
		}}
		field="assets"
		label={m.assets()}
	/>
	<AutocompleteSelect
		multiple
		{form}
		optionsEndpoint="evidences"
		optionsInfoFields={EVIDENCE_OPTIONS_INFO_FIELDS}
		lazy
		optionsLabelField="auto"
		optionsExtraFields={[['folder', 'str']]}
		field="evidences"
		label={m.evidences()}
	/>
	<AutocompleteSelect
		{form}
		multiple
		optionsEndpoint="actors"
		lazy
		optionsLabelField="str"
		optionsInfoFields={{
			fields: [{ field: 'type', translate: true }],
			position: 'prefix'
		}}
		field="authors"
		cacheLock={cacheLocks['authors']}
		bind:cachedValue={formDataCache['authors']}
		label={m.authors()}
	/>
	<AutocompleteSelect
		{form}
		multiple
		optionsEndpoint="actors"
		lazy
		optionsLabelField="str"
		optionsInfoFields={{
			fields: [{ field: 'type', translate: true }],
			position: 'prefix'
		}}
		field="reviewers"
		cacheLock={cacheLocks['reviewers']}
		bind:cachedValue={formDataCache['reviewers']}
		label={m.reviewers()}
	/>
	<AutocompleteSelect
		multiple
		{form}
		createFromSelection={true}
		optionsEndpoint="filtering-labels"
		optionsLabelField="label"
		translateOptions={false}
		field="filtering_labels"
		helpText={m.labelsHelpText()}
		label={m.labels()}
		allowUserOptions="append"
	/>
	<TextField
		type="date"
		{form}
		field="due_date"
		label={m.dueDate()}
		helpText={m.dueDateHelpText()}
		cacheLock={cacheLocks['due_date']}
		bind:cachedValue={formDataCache['due_date']}
	/>
	<MarkdownField
		{form}
		field="observation"
		label={m.observation()}
		cacheLock={cacheLocks['observation']}
		bind:cachedValue={formDataCache['observation']}
	/>
	{#if !page.data.user.is_third_party}
		<Checkbox
			{form}
			field="is_locked"
			label={m.isLocked()}
			helpText={m.isLockedHelpText()}
			cacheLock={cacheLocks['is_locked']}
			bind:cachedValue={formDataCache['is_locked']}
		/>
		<Checkbox
			{form}
			field="auto_sync"
			label={m.autoSync()}
			helpText={m.autoSyncHelpText()}
			cacheLock={cacheLocks['auto_sync']}
			bind:cachedValue={formDataCache['auto_sync']}
		/>
	{/if}
</Dropdown>
