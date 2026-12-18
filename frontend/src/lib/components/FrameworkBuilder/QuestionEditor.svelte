<script lang="ts">
	import { getModalStore, confirmModal } from '#lib/components/Modals/stores.js';
	import { slide } from '#lib/components/utils/transitions.js';
	import {
		getBuilderContext,
		getTranslation,
		withTranslation,
		type Question
	} from './builder-state';
	import TypeSelector from './TypeSelector.svelte';
	import ChoiceListEditor from './ChoiceListEditor.svelte';
	import DependsOnEditor from './DependsOnEditor.svelte';
	import {
		QUESTION_TYPES,
		inferVariant,
		defaultConfigFor,
		REFERENCEABLE_MODELS
	} from './builder-utils.svelte';
	import ConfirmAction from './ConfirmAction.svelte';
	import { loadObjectReferenceFilterOptions } from './object-reference-filters';
	import { m } from '#paraglide/messages.js';
	import { safeTranslate } from '#lib/utils/i18n.js';

	const modalStore = getModalStore();

	interface Props {
		question: Question;
		reqNodeId: string;
		qIndex: number;
		siblingQuestions: Question[];
	}

	let { question, reqNodeId, qIndex, siblingQuestions }: Props = $props();

	const builder = getBuilderContext();
	const {
		framework: frameworkStore,
		errors: errorsStore,
		activeLanguage: activeLanguageStore
	} = builder;

	let expanded = $state(false);

	const isChoiceType = $derived(
		question.type === 'unique_choice' || question.type === 'multiple_choice'
	);

	const currentVariant = $derived(inferVariant(question));
	const variantInfo = $derived(
		QUESTION_TYPES.find((t) => t.value === currentVariant) ?? QUESTION_TYPES[0]
	);

	const sliderMin = $derived(Number((question.config as { min?: number } | null)?.min ?? 0));
	const sliderMax = $derived(Number((question.config as { max?: number } | null)?.max ?? 100));
	const sliderStep = $derived(Number((question.config as { step?: number } | null)?.step ?? 1));

	const fileConfig = $derived((question.config as Record<string, unknown> | null) ?? {});
	// A question on one of the form's scales gets its levels as choices on import.
	const scale = $derived.by(() => {
		const ref = (question.config as { scale?: string } | null)?.scale;
		return ref
			? (($frameworkStore.scales_definition ?? []).find((s) => s.ref_id === ref) ?? {
					ref_id: ref,
					levels: []
				})
			: null;
	});
	const stage = $derived((question.config as { stage?: string } | null)?.stage);
	const scales = $derived($frameworkStore.scales_definition ?? []);

	// A scale replaces the question's own choices: offered only while it has none.
	function setScale(ref: string) {
		const {
			scale: _s,
			stage: _st,
			...rest
		} = (question.config as Record<string, unknown> | null) ?? {};
		saveField('config', ref ? { ...rest, scale: ref } : Object.keys(rest).length ? rest : null);
	}

	function setStage(value: string) {
		const { stage: _st, ...rest } = (question.config as Record<string, unknown> | null) ?? {};
		const next = value
			.trim()
			.toLowerCase()
			.replace(/[^a-z0-9_]+/g, '_');
		saveField('config', next && next !== 'current' ? { ...rest, stage: next } : rest);
	}
	const fileMultiple = $derived(!!fileConfig.multiple);
	const fileMaxFiles = $derived(Number(fileConfig.max_files ?? 1));
	const fileMaxSize = $derived(Number(fileConfig.max_size_mb ?? 10));
	const fileAccept = $derived(String(fileConfig.accept ?? ''));

	const refModel = $derived(String(fileConfig.model ?? 'applied_control'));
	const refMultiple = $derived(!!fileConfig.multiple);
	const refFilters = $derived(
		(fileConfig.filters && typeof fileConfig.filters === 'object'
			? (fileConfig.filters as Record<string, unknown>)
			: {}) as Record<string, unknown>
	);
	const refAssetType = $derived(String(refFilters.asset_type ?? ''));
	const refFilteringLabels = $derived.by(() => {
		const raw = refFilters.filtering_labels;
		if (Array.isArray(raw)) return raw.map(String);
		return typeof raw === 'string' && raw ? [raw] : [];
	});
	const refFolder = $derived(String(refFilters.folder ?? ''));

	let refFolders = $state<{ id: string; label: string }[]>([]);
	let refLabels = $state<{ id: string; label: string }[]>([]);
	let referenceOptionsRequested = false;
	$effect(() => {
		if ((question.type as string) !== 'object_reference' || referenceOptionsRequested) return;
		referenceOptionsRequested = true;
		loadObjectReferenceFilterOptions()
			.then(({ folders, labels }) => {
				refFolders = folders;
				refLabels = labels;
			})
			.catch(() => {});
	});

	function patchReferenceFilters(patch: Record<string, unknown>) {
		const currentConfig = (question.config as Record<string, unknown> | null) ?? {};
		const filters = { ...refFilters, ...patch };
		for (const key of Object.keys(filters)) {
			const value = filters[key];
			if (
				value === '' ||
				value === null ||
				value === undefined ||
				(Array.isArray(value) && value.length === 0)
			) {
				delete filters[key];
			}
		}
		const { filters: _filters, ...rest } = currentConfig;
		saveField('config', Object.keys(filters).length ? { ...rest, filters } : rest);
	}

	// Real-time mirror of the publish-time slider validation in `builder-state.ts`,
	// so authors see the problem while editing instead of only when they click
	// Publish. Saves still go through — blocking autosave on transient invalid
	// intermediate states would lose user input.
	const sliderConfigError = $derived.by(() => {
		if (currentVariant !== 'number:slider') return null;
		if (!(sliderMin < sliderMax)) return m.sliderMinMustBeLessThanMax();
		if (!(sliderStep > 0)) return m.sliderStepMustBeGreaterThanZero();
		if (sliderStep > sliderMax - sliderMin) return m.sliderStepCannotExceedRange();
		return null;
	});

	const dependsOnLabel = $derived.by(() => {
		if (!question.depends_on) return null;
		const dep = question.depends_on as { question: string; answers: string[] };
		const src = siblingQuestions.find((q) => q.urn === dep.question);
		if (!src) return null;
		// `ref` = the source question's ref_id (or 'Q' placeholder when blank);
		// `count` = number of answer choices that trigger this dependency.
		return m.builderShownWhenAnswers({
			ref: src.ref_id || 'Q',
			count: dep.answers.length
		});
	});

	// Available questions for depends_on: only those before this question in order
	const availableForDependsOn = $derived(
		siblingQuestions.filter((q) => q.order < question.order && q.id !== question.id)
	);

	async function saveField(field: string, value: unknown) {
		await builder.updateQuestion(question.id, { [field]: value });
	}

	async function changeVariant(newVariant: string) {
		const info = QUESTION_TYPES.find((t) => t.value === newVariant);
		if (!info) return;
		const newStoredType = info.storedType;
		if (
			isChoiceType &&
			newStoredType !== 'unique_choice' &&
			newStoredType !== 'multiple_choice' &&
			question.choices.length > 0
		) {
			if (!(await confirmModal(modalStore, m.builderChangeTypeWarning()))) return;
		}
		await builder.updateQuestion(question.id, {
			type: newStoredType,
			config: defaultConfigFor(newVariant)
		});
	}

	function updateSliderConfig(patch: Record<string, number>) {
		const current = (question.config as Record<string, unknown> | null) ?? { widget: 'slider' };
		saveField('config', { ...current, ...patch });
	}

	function patchConfig(patch: Record<string, unknown>) {
		const current = (question.config as Record<string, unknown> | null) ?? {};
		saveField('config', { ...current, ...patch });
	}
</script>

<div class="group flex items-start gap-1">
	<!-- Collapsed view -->
	{#if !expanded}
		<span
			class="text-gray-300 group-hover:text-surface-500 cursor-grab pt-2 pl-1"
			data-drag-handle
			aria-hidden="true"
		>
			<i class="fa-solid fa-grip-vertical text-xs"></i>
		</span>
		<button
			type="button"
			class="flex-1 flex items-center gap-3 px-2 py-2 rounded-lg hover:bg-surface-50-950 transition-colors text-left"
			onclick={() => (expanded = true)}
		>
			<span class="w-6 h-6 rounded flex items-center justify-center {variantInfo.color}">
				<i class="fa-solid {variantInfo.icon} text-xs"></i>
			</span>
			<span class="flex-1 text-sm text-surface-700-300 truncate">
				{#if $activeLanguageStore}
					{@const translated = getTranslation(question.translations, $activeLanguageStore, 'text')}
					<span class="text-surface-500">{question.text || m.builderUntitled()}</span>
					{#if translated}
						<span class="text-blue-600 ml-1">| {translated}</span>
					{:else}
						<span class="text-amber-500 ml-1" title={m.builderNotTranslated()}>*</span>
					{/if}
				{:else}
					{question.text || m.builderUntitledQuestion()}
				{/if}
			</span>
			{#if dependsOnLabel}
				<span class="text-xs text-amber-600 bg-amber-50 px-1.5 py-0.5 rounded">
					<i class="fa-solid fa-link text-[10px] mr-0.5"></i>
					{dependsOnLabel}
				</span>
			{/if}
			<span class="text-xs font-medium px-2 py-0.5 rounded {variantInfo.color}">
				{variantInfo.label}
			</span>
		</button>
	{/if}

	<!-- Expanded view -->
	{#if expanded}
		<span
			class="text-gray-300 group-hover:text-surface-500 cursor-grab pt-5 pl-1"
			data-drag-handle
			aria-hidden="true"
		>
			<i class="fa-solid fa-grip-vertical text-xs"></i>
		</span>
		<div
			transition:slide={{ duration: 200 }}
			class="flex-1 border border-surface-200-800 rounded-lg p-4 space-y-3 bg-surface-50-950"
		>
			<div class="flex items-center justify-between">
				<TypeSelector {currentVariant} onselect={changeVariant} />
				<div class="flex items-center gap-2">
					<ConfirmAction
						message={m.builderDeleteThisQuestion()}
						onconfirm={() => builder.deleteQuestion(reqNodeId, qIndex)}
						confirmLabel={m.yes()}
						triggerClass="text-gray-300 hover:text-red-500 transition-colors"
						confirmClass="text-xs text-red-600 font-medium px-2 py-0.5 rounded bg-red-50 hover:bg-red-100"
					/>
					<button
						type="button"
						class="text-surface-500 hover:text-surface-600-400"
						onclick={() => (expanded = false)}
					>
						<i class="fa-solid fa-chevron-up text-xs"></i>
					</button>
				</div>
			</div>

			{#if currentVariant === 'number:slider'}
				<div class="grid grid-cols-3 gap-2">
					<label class="block">
						<span class="text-xs text-surface-600-400">{m.sliderMin()}</span>
						<input
							type="number"
							value={sliderMin}
							class="input w-full text-sm border border-surface-200-800 rounded px-2 py-1 focus:border-blue-500 outline-hidden focus-visible:ring-2 focus-visible:ring-blue-500/40"
							onchange={(e) => updateSliderConfig({ min: Number(e.currentTarget.value) })}
						/>
					</label>
					<label class="block">
						<span class="text-xs text-surface-600-400">{m.sliderMax()}</span>
						<input
							type="number"
							value={sliderMax}
							class="input w-full text-sm border border-surface-200-800 rounded px-2 py-1 focus:border-blue-500 outline-hidden focus-visible:ring-2 focus-visible:ring-blue-500/40"
							onchange={(e) => updateSliderConfig({ max: Number(e.currentTarget.value) })}
						/>
					</label>
					<label class="block">
						<span class="text-xs text-surface-600-400">{m.sliderStep()}</span>
						<input
							type="number"
							value={sliderStep}
							min="0"
							class="input w-full text-sm border border-surface-200-800 rounded px-2 py-1 focus:border-blue-500 outline-hidden focus-visible:ring-2 focus-visible:ring-blue-500/40"
							onchange={(e) => updateSliderConfig({ step: Number(e.currentTarget.value) })}
						/>
					</label>
				</div>
			{/if}

			{#if currentVariant === 'file'}
				<div class="flex flex-wrap items-center gap-3">
					<label class="flex items-center gap-1.5">
						<input
							type="checkbox"
							class="checkbox"
							checked={fileMultiple}
							onchange={(e) =>
								patchConfig({
									multiple: e.currentTarget.checked,
									max_files: e.currentTarget.checked ? Math.max(fileMaxFiles, 2) : 1
								})}
						/>
						<span class="text-xs text-surface-600-400">{m.builderFileMultiple()}</span>
					</label>
					{#if fileMultiple}
						<label class="flex items-center gap-1.5">
							<span class="text-xs text-surface-600-400">{m.builderFileMaxFiles()}</span>
							<input
								type="number"
								min="1"
								class="input w-20 text-xs"
								value={fileMaxFiles}
								onchange={(e) => patchConfig({ max_files: Number(e.currentTarget.value) })}
							/>
						</label>
					{/if}
					<label class="flex items-center gap-1.5">
						<span class="text-xs text-surface-600-400">{m.builderFileMaxSize()}</span>
						<input
							type="number"
							min="1"
							class="input w-20 text-xs"
							value={fileMaxSize}
							onchange={(e) => patchConfig({ max_size_mb: Number(e.currentTarget.value) })}
						/>
					</label>
					<label class="flex items-center gap-1.5">
						<span class="text-xs text-surface-600-400">{m.builderFileAccept()}</span>
						<input
							type="text"
							class="input w-40 text-xs"
							placeholder=".pdf,.docx"
							value={fileAccept}
							onchange={(e) => patchConfig({ accept: e.currentTarget.value })}
						/>
					</label>
				</div>
				<p class="text-[10px] text-surface-500">{m.builderFileHint()}</p>
			{/if}

			{#if question.type === 'object_reference'}
				<div class="flex flex-wrap items-center gap-3">
					<label class="flex items-center gap-1.5">
						<span class="text-xs text-surface-600-400">{m.builderReferenceModel()}</span>
						<select
							class="select text-xs"
							value={refModel}
							onchange={(e) => patchConfig({ model: e.currentTarget.value, filters: null })}
						>
							{#each REFERENCEABLE_MODELS as model}
								<option value={model}>{safeTranslate(model)}</option>
							{/each}
						</select>
					</label>
					<label class="flex items-center gap-1.5">
						<input
							type="checkbox"
							class="checkbox"
							checked={refMultiple}
							onchange={(e) => patchConfig({ multiple: e.currentTarget.checked })}
						/>
						<span class="text-xs text-surface-600-400">{m.builderReferenceMultiple()}</span>
					</label>
				</div>
				<div class="mt-2 flex flex-wrap items-center gap-3">
					{#if refModel === 'asset'}
						<label class="flex items-center gap-1.5">
							<span class="text-xs text-surface-600-400">{safeTranslate('type')}</span>
							<select
								class="select text-xs"
								value={refAssetType}
								onchange={(e) => patchReferenceFilters({ asset_type: e.currentTarget.value })}
							>
								<option value={''}>—</option>
								<option value="PR">{safeTranslate('primary')}</option>
								<option value="SP">{safeTranslate('support')}</option>
							</select>
						</label>
					{/if}
					{#if refModel !== 'perimeter'}
						<label class="flex items-center gap-1.5">
							<span class="text-xs text-surface-600-400">{safeTranslate('labels')}</span>
							<select
								class="select text-xs"
								multiple
								value={refFilteringLabels}
								onchange={(e) =>
									patchReferenceFilters({
										filtering_labels: Array.from(e.currentTarget.selectedOptions).map(
											(option) => option.value
										)
									})}
							>
								{#each refLabels as label (label.id)}
									<option value={label.label}>{label.label}</option>
								{/each}
							</select>
						</label>
					{/if}
					<label class="flex items-center gap-1.5">
						<span class="text-xs text-surface-600-400">{safeTranslate('folder')}</span>
						<select
							class="select text-xs"
							value={refFolder}
							onchange={(e) => patchReferenceFilters({ folder: e.currentTarget.value })}
						>
							<option value={''}>—</option>
							{#each refFolders as folder (folder.id)}
								<option value={folder.id}>{folder.label}</option>
							{/each}
						</select>
					</label>
				</div>
				<p class="text-[10px] text-surface-500">{m.builderReferenceHint()}</p>
			{/if}

			{#if sliderConfigError}
				<p class="text-xs text-amber-600">
					<i class="fa-solid fa-triangle-exclamation mr-1"></i>
					{sliderConfigError}
				</p>
			{/if}

			{#if currentVariant === 'unique_choice:slider' && question.choices.length < 2 && !scale}
				<p class="text-xs text-amber-600">
					<i class="fa-solid fa-triangle-exclamation mr-1"></i>
					{m.sliderNeedsAtLeastTwoChoices()}
				</p>
			{/if}

			<!-- Question text -->
			{#if $activeLanguageStore}
				{@const lang = $activeLanguageStore}
				<div class="grid grid-cols-2 gap-3">
					<textarea
						value={question.text ?? ''}
						readonly
						rows="2"
						class="w-full text-sm border border-surface-100-900 rounded-lg px-3 py-2 resize-none text-surface-500 bg-surface-50-950 cursor-default"
					></textarea>
					<textarea
						value={getTranslation(question.translations, lang, 'text')}
						placeholder={m.builderTranslateQuestion()}
						rows="2"
						class="input w-full text-sm border border-surface-200-800 rounded-lg px-3 py-2 focus:border-blue-500 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 resize-y"
						onblur={(e) => {
							saveField(
								'translations',
								withTranslation(question.translations, lang, 'text', e.currentTarget.value)
							);
						}}
					></textarea>
				</div>
			{:else}
				<textarea
					value={question.text ?? ''}
					placeholder={m.builderQuestionTextPlaceholder()}
					rows="2"
					class="input w-full text-sm border border-surface-200-800 rounded-lg px-3 py-2 focus:border-blue-500 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 resize-y"
					onblur={(e) => {
						saveField('text', e.currentTarget.value);
					}}
				></textarea>
			{/if}

			<!-- Metadata row -->
			<div class="grid grid-cols-3 gap-2">
				<label class="block">
					<span class="text-xs text-surface-600-400">{m.refId()}</span>
					<input
						type="text"
						value={question.ref_id ?? ''}
						class="input w-full text-sm border border-surface-200-800 rounded px-2 py-1 focus:border-blue-500 outline-hidden focus-visible:ring-2 focus-visible:ring-blue-500/40"
						onblur={(e) => {
							saveField('ref_id', e.currentTarget.value || null);
						}}
					/>
				</label>
				<label class="block">
					<span class="text-xs text-surface-600-400">{m.builderWeight()}</span>
					<input
						type="number"
						value={question.weight}
						min="0"
						class="input w-full text-sm border border-surface-200-800 rounded px-2 py-1 focus:border-blue-500 outline-hidden focus-visible:ring-2 focus-visible:ring-blue-500/40"
						onchange={(e) => {
							const val = Number(e.currentTarget.value) || 1;
							saveField('weight', val);
						}}
					/>
				</label>
				{#if builder.mode === 'quick_form'}
					<label class="flex items-center gap-2 pt-5 text-xs text-surface-600-400 cursor-pointer">
						<input
							type="checkbox"
							checked={question.required ?? true}
							class="w-4 h-4 rounded border-surface-300-700 cursor-pointer"
							onchange={(e) => saveField('required', e.currentTarget.checked)}
						/>
						{m.builderRequired()}
					</label>
				{/if}
				<label class="block">
					<span class="text-xs text-surface-600-400">{m.annotation()}</span>
					<input
						type="text"
						value={question.annotation ?? ''}
						placeholder={m.builderAnnotationOptional()}
						class="input w-full text-sm border border-surface-200-800 rounded px-2 py-1 focus:border-blue-500 outline-hidden focus-visible:ring-2 focus-visible:ring-blue-500/40"
						onblur={(e) => {
							saveField('annotation', e.currentTarget.value || null);
						}}
					/>
				</label>
			</div>

			<!-- Choice list for choice types; a scale's levels are its choices. -->
			{#if isChoiceType && (scale || (!question.choices.length && scales.length))}
				<div
					class="rounded-base border border-surface-200-800 p-2 text-xs space-y-2"
					data-testid="question-scale"
				>
					<label class="flex flex-wrap items-center gap-2">
						<span class="font-semibold text-surface-700-300"
							><i class="fa-solid fa-ruler-horizontal mr-1"></i>{m.builderUseScale()}</span
						>
						<select
							class="select w-auto text-xs py-1"
							value={scale?.ref_id ?? ''}
							onchange={(e) => setScale(e.currentTarget.value)}
						>
							<option value="">{m.builderCustomChoices()}</option>
							{#each scales as s, i (i)}
								<option value={s.ref_id}>{s.label || s.ref_id}</option>
							{/each}
						</select>
					</label>
					{#if scale}
						{#if scale.levels.length}
							<ol class="flex flex-wrap gap-1">
								{#each scale.levels as level, i (i)}
									<li class="badge preset-tonal-surface" title={level.description}>
										{level.label}
									</li>
								{/each}
							</ol>
						{:else}
							<p class="text-error-600-400">{m.builderQuestionScaleMissing()}</p>
						{/if}
						<label class="flex flex-wrap items-center gap-2">
							<span class="text-surface-600-400">{m.builderQuestionStage()}</span>
							<input
								class="input w-40 text-xs py-1"
								value={stage ?? ''}
								placeholder="current"
								onblur={(e) => setStage(e.currentTarget.value)}
							/>
							<span class="text-surface-500">{m.builderQuestionStageHelp()}</span>
						</label>
					{/if}
				</div>
			{/if}
			{#if isChoiceType && !scale}
				<ChoiceListEditor
					choices={question.choices}
					{reqNodeId}
					{qIndex}
					implementationGroups={$frameworkStore.implementation_groups_definition}
					minScore={$frameworkStore.min_score}
					maxScore={$frameworkStore.max_score}
				/>
			{/if}

			<!-- Depends on -->
			<DependsOnEditor {question} availableQuestions={availableForDependsOn} />

			{#if $errorsStore.has(`question-${question.id}`)}
				<p class="text-xs text-red-600">
					{$errorsStore.get(`question-${question.id}`)}
				</p>
			{/if}
		</div>
	{/if}
</div>
