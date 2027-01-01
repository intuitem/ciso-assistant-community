<script lang="ts">
	import type { Snippet } from 'svelte';
	import { formFieldProxy, type SuperForm } from 'sveltekit-superforms';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { isDark, isQuestionVisible } from '#lib/utils/helpers.js';
	import * as m from '#paraglide/messages.js';
	import { Tooltip } from '@skeletonlabs/skeleton-svelte';
	import SliderInput from './SliderInput.svelte';

	interface Props {
		class?: string;
		label?: string;
		shallow?: boolean;
		form?: SuperForm<Record<string, any>>;
		initialValue?: any;
		questions?: any;
		/** Every question of the form when `questions` is one page of it, for conditions across pages. */
		allQuestions?: Record<string, any>;
		field: string;
		helpText?: string;
		onChange?: (urn: string, newAnswer: any) => void;
		disabled?: boolean;
		/** {question urn: [attachment]} — file questions are answered by uploading. */
		attachments?: Record<string, any[]>;
		onUpload?: (urn: string, file: File) => Promise<void> | void;
		onRemoveAttachment?: (urn: string, attachmentId: string) => Promise<void> | void;
		/** Where to open an attached file. Absent on surfaces that store nothing. */
		attachmentHref?: (attachment: any) => string;
		/** {question urn: [{id, label, folder}]} — resolved names for stored ids. */
		references?: Record<string, any[]>;
		/** Search the objects an object-reference question may point at. */
		onSearchReferences?: (urn: string, search: string) => Promise<any[]>;
		/** Object-reference questions shown but not editable (e.g. a fixed subject). */
		lockedUrns?: string[];
		/** Respondent wording: "Required" in words, no question type, saves on blur only. */
		plain?: boolean;
		/** Alone on screen: larger text, and the number key that picks each choice. */
		single?: boolean;
		/** Shown under each question, given its URN. */
		note?: Snippet<[string]>;
	}

	let {
		class: _class = 'w-fit',
		label,
		shallow = false,
		form,
		questions = {},
		allQuestions = questions,
		initialValue = {},
		field,
		helpText,
		onChange = () => {},
		disabled = false,
		attachments = {},
		onUpload,
		onRemoveAttachment,
		attachmentHref,
		references = {},
		onSearchReferences,
		lockedUrns = [],
		plain = false,
		single = false,
		note
	}: Props = $props();

	const questionEntries = $derived(Object.entries(questions ?? {}));

	// Object-reference pickers: one open dropdown at a time, results per question.
	let refOpen = $state<string | null>(null);
	let refSearch = $state<Record<string, string>>({});
	let refResults = $state<Record<string, any[]>>({});
	let refBusy = $state<Record<string, boolean>>({});

	// Typing fires a search per keystroke and they can land out of order; only the
	// newest one may write.
	const refSeq: Record<string, number> = {};

	async function searchReferences(urn: string) {
		if (!onSearchReferences) return;
		const seq = (refSeq[urn] = (refSeq[urn] ?? 0) + 1);
		refBusy[urn] = true;
		try {
			const results = await onSearchReferences(urn, refSearch[urn] ?? '');
			if (seq === refSeq[urn]) refResults[urn] = results;
		} finally {
			if (seq === refSeq[urn]) refBusy[urn] = false;
		}
	}

	function toggleReference(urn: string, question: any, option: any) {
		const current: string[] = Array.isArray(internalAnswers[urn]) ? internalAnswers[urn] : [];
		const multiple = !!question.config?.multiple;
		let next: string[];
		if (current.includes(option.id)) next = current.filter((id) => id !== option.id);
		else next = multiple ? [...current, option.id] : [option.id];
		internalAnswers[urn] = next;
		const known = [...(references[urn] ?? []), ...(refResults[urn] ?? [])];
		references[urn] = next.map(
			(id) => known.find((o) => o.id === id) ?? { id, label: id, folder: null }
		);
		if (!multiple) refOpen = null;
		onChange(urn, next);
	}

	let uploading = $state<Record<string, boolean>>({});
	let uploadError = $state<Record<string, string>>({});

	const humanSize = (bytes: number) =>
		bytes >= 1024 * 1024
			? `${(bytes / 1024 / 1024).toFixed(1)} MB`
			: `${Math.max(1, Math.round(bytes / 1024))} KB`;

	async function handleFiles(urn: string, input: HTMLInputElement) {
		if (!onUpload) return;
		const files = [...(input.files ?? [])];
		input.value = '';
		uploadError[urn] = '';
		uploading[urn] = true;
		try {
			for (const file of files) await onUpload(urn, file);
		} catch (e) {
			uploadError[urn] = e instanceof Error ? e.message : String(e);
		} finally {
			uploading[urn] = false;
		}
	}

	const { value } = form ? formFieldProxy(form, field) : {};

	let internalAnswers = $state(value ? $value : $state.snapshot(initialValue));
	let questionBuffers = $state<Record<string, string>>({});

	export function setAnswer(urn: string, answer: any) {
		// Text still being typed stays.
		if (questionBuffers[urn] === (internalAnswers[urn] || '')) questionBuffers[urn] = answer || '';
		internalAnswers[urn] = answer;
	}

	// Initialize buffers for text questions
	$effect(() => {
		Object.entries(questions).forEach(([urn, question]) => {
			if ((question.type === 'text' || question.type === 'number') && !(urn in questionBuffers)) {
				questionBuffers[urn] = internalAnswers[urn] || '';
			}
		});
	});

	$effect(() => {
		if (value) {
			$value = internalAnswers;
		}
	});

	function toggleSelection(urn: string, optionUrn: string) {
		if (!Array.isArray(internalAnswers[urn])) {
			internalAnswers[urn] = [];
		}
		if (internalAnswers[urn].includes(optionUrn)) {
			internalAnswers[urn] = internalAnswers[urn].filter((val) => val !== optionUrn);
		} else {
			internalAnswers[urn] = [...internalAnswers[urn], optionUrn];
		}
		onChange(urn, internalAnswers[urn]);
	}

	function saveTextAnswer(urn: string) {
		internalAnswers[urn] = questionBuffers[urn];
		onChange(urn, internalAnswers[urn]);
	}

	// Leaving the field commits it; the check/cross buttons stay as a shortcut.
	function commitOnBlur(urn: string, event: FocusEvent) {
		const next = event.relatedTarget as HTMLElement | null;
		// Revert blurs the field first; committing would save what it exists to discard.
		if (next?.dataset?.answerAction === 'revert') return;
		if (questionBuffers[urn] !== (internalAnswers[urn] ?? '')) saveTextAnswer(urn);
	}

	function resetTextAnswer(urn: string) {
		questionBuffers[urn] = internalAnswers[urn] || '';
	}

	function sanitizeColor(color: string): string {
		// Only allow hex colors, rgb(), rgba(), or named colors
		const validColorRegex = /^(#[0-9A-Fa-f]{3,6}|rgb\(|rgba\(|[a-z]+)$/;
		return validColorRegex.test(color) ? color : '';
	}

	const choiceList = $derived(
		single
			? 'flex flex-col gap-2.5'
			: 'flex flex-col gap-1.5 rounded-lg border border-surface-200-800 p-1.5'
	);
	const choiceText = $derived(single ? 'min-w-0 flex-1' : '');
	const fieldClass = $derived(
		single
			? 'not-focus:ring-surface-400-600! bg-white! dark:bg-surface-950! px-4! py-3! leading-normal!'
			: ''
	);

	function choiceClass(selected: boolean) {
		const off = disabled ? 'opacity-50 cursor-not-allowed' : '';
		if (!single)
			return `rounded-base border border-surface-300-700 px-3 py-2 text-left shadow-sm transition-all duration-150 ${selected ? 'preset-filled-primary-500' : 'bg-surface-100-900 hover:bg-surface-300-700'} ${off}`;
		return `flex min-h-14 w-full items-center gap-3.5 rounded-base border px-4 py-3 text-left transition-colors [--accent:var(--color-primary-500)] [--on-accent:white] dark:[--accent:var(--color-primary-400)] ${selected ? 'border-(--accent) bg-[color-mix(in_oklab,var(--accent)_12%,white)] font-semibold dark:bg-(--accent)/10 ring-1 ring-(--accent) ring-inset' : 'border-surface-300-700 bg-linear-to-b from-white to-surface-50 shadow-[inset_0_1px_0_white,0_1px_1px_rgb(15_23_42/0.08)] hover:border-(--accent) dark:from-white/7 dark:to-white/3 dark:shadow-[inset_0_1px_0_rgb(255_255_255/0.08)]'} ${off}`;
	}

	function choiceStyle(selected: boolean, optionColor: string) {
		if (!selected) return '';
		const color = sanitizeColor(optionColor);
		if (!single) return `background-color: ${color}; color: white;`;
		return color ? `--accent: ${color}; --on-accent: ${isDark(color) ? 'white' : 'black'}` : '';
	}
</script>

{#snippet choiceKey(n: number, selected: boolean)}
	{#if single && n < 10}
		<kbd
			class="grid size-6.5 shrink-0 place-items-center rounded border font-sans text-[13px] font-semibold {selected
				? 'border-(--accent) bg-(--accent) text-(--on-accent)'
				: 'border-primary-200 bg-primary-50 text-primary-700 dark:border-primary-400/40 dark:bg-primary-400/15 dark:text-white'}"
			aria-hidden="true">{(n + 1) % 10}</kbd
		>
	{/if}
{/snippet}

{#snippet choiceMark(selected: boolean, many = false)}
	{#if single && (many || selected)}
		<span
			class="grid size-5.5 shrink-0 place-items-center text-xs {many
				? 'rounded border-2'
				: 'rounded-full'} {selected
				? 'border-(--accent) bg-(--accent) text-(--on-accent)'
				: 'border-surface-300-700'}"
			aria-hidden="true"
		>
			{#if selected}<i class="fa-solid fa-check"></i>{/if}
		</span>
	{/if}
{/snippet}

<div>
	{#if label}
		<label class="text-sm font-semibold" for={field}>{label}</label>
	{/if}

	<ul class="control flex flex-col gap-4 whitespace-pre-line">
		{#each questionEntries as [urn, question], i}
			{@const group = question.config?.group}
			{#if group && group !== questionEntries[i - 1]?.[1].config?.group}
				<li
					class="mt-2 border-l-4 border-surface-300-700 pl-3 text-sm font-semibold"
					style:border-color={question.config?.group_color}
					style:color={question.config?.group_color}
				>
					{group}
				</li>
			{/if}
			<!-- Only render if visible according to depends_on -->
			{#if isQuestionVisible(question, internalAnswers, allQuestions)}
				<li
					class="flex flex-col justify-between {single
						? 'gap-5'
						: 'gap-2 rounded-xl border border-surface-200-800 bg-surface-50-950 px-4 py-3'}"
					data-question-urn={urn}
				>
					<p
						class="flex flex-wrap items-baseline gap-x-2 font-semibold {single
							? 'text-3xl leading-tight font-bold tracking-tight sm:text-4xl'
							: ''}"
					>
						<span class={single ? 'text-balance' : ''}>{question.text}</span>
						{#if question.required === false}
							<span class="text-xs font-normal text-surface-400">{m.optional()}</span>
						{:else if plain}
							<span
								class="text-xs font-semibold tracking-normal {single
									? 'text-error-700-300'
									: 'text-error-600-400'} first-letter:uppercase inline-block">{m.required()}</span
							>
						{:else}
							<span
								class="text-sm font-bold {single ? 'text-error-700-300' : 'text-error-500'}"
								title={m.required()}>*</span
							>
						{/if}
						{#if !plain && !single}
							<span class="text-[11px] font-normal uppercase tracking-wide text-surface-400"
								>{safeTranslate(question.type)}</span
							>
						{/if}
					</p>
					{#if question.annotation && !shallow}
						<p class="{single ? 'text-sm' : 'text-xs'} text-surface-600-400 whitespace-pre-line">
							{question.annotation}
						</p>
					{/if}

					{#if shallow}
						{#if Array.isArray(internalAnswers[urn]) && internalAnswers[urn].length > 0}
							{#each internalAnswers[urn] as answerUrn}
								{#if question.choices.find((choice) => choice.urn === answerUrn)}
									<p class="text-primary-500 font-semibold">
										{question.choices.find((choice) => choice.urn === answerUrn).value}
									</p>
								{:else}
									<p class="text-primary-500 font-semibold">{answerUrn}</p>
								{/if}
							{/each}
						{:else if question.choices?.find((choice) => choice.urn === internalAnswers[urn])}
							<p class="text-primary-500 font-semibold">
								{question.choices.find((choice) => choice.urn === internalAnswers[urn]).value}
							</p>
						{:else if internalAnswers[urn] === true}
							<p class="text-primary-500 font-semibold">{m.yes()}</p>
						{:else if internalAnswers[urn] === false}
							<p class="text-primary-500 font-semibold">{m.no()}</p>
						{:else if internalAnswers[urn] != null}
							<p class="text-primary-500 font-semibold">{internalAnswers[urn]}</p>
						{:else}
							<p class="text-surface-400-600 italic">{m.noAnswer()}</p>
						{/if}
					{:else if question.type === 'unique_choice'}
						{#if question.config?.widget === 'slider' && question.choices.length >= 2}
							<SliderInput
								large={single}
								mode="choice"
								choices={question.choices}
								value={internalAnswers[urn] ?? null}
								{disabled}
								ariaLabel={question.text}
								onChange={(v) => {
									internalAnswers[urn] = v;
									onChange(urn, v);
								}}
							/>
						{:else}
							<div class={choiceList}>
								{#each question.choices as option, n}
									{@const selected = internalAnswers[urn] === option.urn}
									<button
										type="button"
										name="question"
										aria-pressed={selected}
										{disabled}
										class={choiceClass(selected)}
										style={choiceStyle(selected, option.color)}
										onclick={() => {
											if (internalAnswers[urn] === option.urn) {
												internalAnswers[urn] = null;
												onChange(urn, null);
											} else {
												internalAnswers[urn] = option.urn;
												onChange(urn, option.urn);
											}
										}}
									>
										{@render choiceKey(n, selected)}<span class={choiceText}>{option.value}</span>
										{#if option.description}
											<Tooltip positioning={{ placement: 'top' }} openDelay={50}>
												<Tooltip.Trigger>
													{#snippet element(attributes)}
														<span {...attributes} class="underline"
															><i class="ml-2 fa-solid fa-circle-info"></i></span
														>
													{/snippet}
												</Tooltip.Trigger>
												<Tooltip.Positioner>
													<Tooltip.Content
														class="card preset-filled max-w-md p-4 break-words whitespace-pre-line"
														>{option.description}</Tooltip.Content
													>
												</Tooltip.Positioner>
											</Tooltip>
										{/if}
										{@render choiceMark(selected)}
									</button>
								{/each}
							</div>
						{/if}
					{:else if question.type === 'multiple_choice'}
						{#if single}<p class="text-sm text-surface-600-400">{m.quickFormSelectAll()}</p>{/if}
						<div class={choiceList}>
							{#each question.choices as option, n}
								{@const selected =
									Array.isArray(internalAnswers[urn]) && internalAnswers[urn].includes(option.urn)}
								<button
									type="button"
									name="question"
									aria-pressed={selected}
									{disabled}
									class={choiceClass(selected)}
									style={choiceStyle(selected, option.color)}
									onclick={() => toggleSelection(urn, option.urn)}
								>
									{@render choiceKey(n, selected)}<span class={choiceText}>{option.value}</span>
									{#if option.description}
										<Tooltip positioning={{ placement: 'top' }} openDelay={50}>
											<Tooltip.Trigger>
												{#snippet element(attributes)}
													<span {...attributes} class="underline"
														><i class="ml-2 fa-solid fa-circle-info"></i></span
													>
												{/snippet}
											</Tooltip.Trigger>
											<Tooltip.Positioner>
												<Tooltip.Content
													class="card preset-filled max-w-md p-4 break-words whitespace-pre-line"
													>{option.description}</Tooltip.Content
												>
											</Tooltip.Positioner>
										</Tooltip>
									{/if}
									{@render choiceMark(selected, true)}
								</button>
							{/each}
						</div>
					{:else if question.type === 'date'}
						<input
							type="date"
							class="input {_class} {fieldClass}"
							{disabled}
							autocomplete="off"
							bind:value={internalAnswers[urn]}
							onchange={(e) => onChange(urn, internalAnswers[urn])}
						/>
					{:else if question.type === 'boolean'}
						<div class={choiceList}>
							{#each [{ value: true, label: m.yes() }, { value: false, label: m.no() }] as option, n}
								{@const selected = internalAnswers[urn] === option.value}
								<button
									type="button"
									name="question"
									aria-pressed={selected}
									{disabled}
									class={choiceClass(selected)}
									onclick={() => {
										internalAnswers[urn] =
											internalAnswers[urn] === option.value ? null : option.value;
										onChange(urn, internalAnswers[urn]);
									}}
								>
									{@render choiceKey(n, selected)}<span class={choiceText}>{option.label}</span>
									{@render choiceMark(selected)}
								</button>
							{/each}
						</div>
					{:else if question.type === 'number'}
						{#if question.config?.widget === 'slider'}
							<SliderInput
								large={single}
								mode="number"
								min={Number(question.config.min ?? 0)}
								max={Number(question.config.max ?? 100)}
								step={Number(question.config.step ?? 1)}
								value={internalAnswers[urn] ?? null}
								{disabled}
								ariaLabel={question.text}
								onChange={(v) => {
									internalAnswers[urn] = v;
									onChange(urn, v);
								}}
							/>
						{:else if form}
							<input
								type="number"
								class="input {_class} {fieldClass}"
								{disabled}
								autocomplete="off"
								bind:value={internalAnswers[urn]}
								onchange={() => onChange(urn, internalAnswers[urn])}
							/>
						{:else}
							<div>
								<input
									type="number"
									class="input {_class} {fieldClass}"
									{disabled}
									autocomplete="off"
									bind:value={questionBuffers[urn]}
									onchange={() => {
										const val = questionBuffers[urn] === '' ? null : Number(questionBuffers[urn]);
										internalAnswers[urn] = val;
										onChange(urn, val);
									}}
								/>
							</div>
						{/if}
					{:else if question.type === 'text'}
						{#if form}
							<textarea
								placeholder=""
								class="input w-full min-h-20 max-h-96 resize-y [field-sizing:content] {_class} {fieldClass}"
								{disabled}
								autocomplete="off"
								bind:value={internalAnswers[urn]}
							></textarea>
						{:else}
							<div>
								<textarea
									placeholder=""
									class="input w-full min-h-20 max-h-96 resize-y [field-sizing:content] {_class} {fieldClass}"
									{disabled}
									autocomplete="off"
									bind:value={questionBuffers[urn]}
									onblur={(e) => commitOnBlur(urn, e)}
								></textarea>
								{#if !plain && !disabled && questionBuffers[urn] !== (internalAnswers[urn] || '')}
									<button
										class="rounded-md w-8 h-8 border shadow-lg hover:bg-green-300 hover:text-green-500 duration-300"
										onclick={() => saveTextAnswer(urn)}
										type="button"
										aria-label="Save observation"
									>
										<i class="fa-solid fa-check opacity-70"></i>
									</button>
									<button
										class="rounded-md w-8 h-8 border shadow-lg hover:bg-red-300 hover:text-red-500 duration-300"
										onclick={() => resetTextAnswer(urn)}
										type="button"
										data-answer-action="revert"
										aria-label="Reset observation"
									>
										<i class="fa-solid fa-xmark opacity-70"></i>
									</button>
								{/if}
							</div>
						{/if}
					{:else if question.type === 'object_reference'}
						{@const picked = references[urn] ?? []}
						{@const locked =
							disabled || lockedUrns.some((u) => u.toLowerCase() === urn.toLowerCase())}
						<div class="flex flex-col gap-2">
							{#if picked.length}
								<ul class="flex flex-col gap-1">
									{#each picked as option (option.id)}
										<li
											class="flex items-center gap-2 rounded-lg border border-surface-200-800 bg-surface-100-900 px-3 py-2 text-sm"
										>
											<i class="fa-solid fa-link text-surface-400"></i>
											<span class="min-w-0 grow truncate">{option.label}</span>
											{#if option.folder}
												<span class="shrink-0 text-xs text-surface-400">{option.folder}</span>
											{/if}
											{#if !locked && onSearchReferences}
												<button
													type="button"
													class="shrink-0 text-surface-400 hover:text-error-500"
													aria-label={m.delete()}
													onclick={() => toggleReference(urn, question, option)}
												>
													<i class="fa-solid fa-xmark"></i>
												</button>
											{/if}
										</li>
									{/each}
								</ul>
								{#if locked && !disabled}
									<p class="text-xs text-surface-500" data-testid="subject-locked">
										<i class="fa-solid fa-lock mr-1"></i>{m.subjectLockedHint()}
									</p>
								{/if}
							{:else if locked || !onSearchReferences}
								<p class="text-xs italic text-surface-400">{m.objectReferenceNone()}</p>
							{/if}

							{#if !locked && onSearchReferences}
								<div class="flex items-center gap-2">
									<input
										type="text"
										class="input {single ? fieldClass : 'text-sm'}"
										placeholder={m.objectReferenceSearch()}
										autocomplete="off"
										bind:value={refSearch[urn]}
										onfocus={() => {
											refOpen = urn;
											if (!refResults[urn]) searchReferences(urn);
										}}
										oninput={() => searchReferences(urn)}
									/>
									{#if refBusy[urn]}
										<i class="fa-solid fa-spinner fa-spin text-xs text-surface-400"></i>
									{/if}
								</div>
								{#if refOpen === urn && (refResults[urn] ?? []).length}
									<ul
										class="max-h-56 overflow-y-auto rounded-lg border border-surface-200-800 bg-surface-50-950"
									>
										{#each refResults[urn] as option (option.id)}
											{@const selected = (internalAnswers[urn] ?? []).includes(option.id)}
											<li>
												<button
													type="button"
													class="flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-surface-100-900 {selected
														? 'text-primary-600'
														: ''}"
													onclick={() => toggleReference(urn, question, option)}
												>
													<i
														class="fa-solid {selected
															? 'fa-circle-check'
															: 'fa-circle'} text-xs opacity-60"
													></i>
													<span class="min-w-0 grow truncate">{option.label}</span>
													{#if option.on_subject}
														<span class="badge preset-tonal-primary shrink-0 text-xs"
															>{m.referenceOnSubject()}</span
														>
													{/if}
													{#if option.folder}
														<span class="shrink-0 text-xs text-surface-400">{option.folder}</span>
													{/if}
												</button>
											</li>
										{/each}
									</ul>
								{/if}
							{/if}
						</div>
					{:else if question.type === 'file'}
						{@const files = attachments[urn] ?? []}
						{@const fileLimit = question.config?.multiple
							? Number(question.config?.max_files) || Infinity
							: 1}
						<div class="flex flex-col gap-2">
							{#if files.length}
								<ul class="flex flex-col gap-1">
									{#each files as file (file.id)}
										<li
											class="flex items-center gap-2 rounded-lg border border-surface-200-800 bg-surface-100-900 px-3 py-2 text-sm"
										>
											<i class="fa-solid fa-paperclip text-surface-400"></i>
											{#if attachmentHref}
												<a
													class="anchor min-w-0 grow truncate"
													href={attachmentHref(file)}
													target="_blank"
													rel="noopener"
													title={m.openFile()}>{file.filename}</a
												>
											{:else}
												<span class="min-w-0 grow truncate">{file.filename}</span>
											{/if}
											<span class="shrink-0 text-xs text-surface-400">{humanSize(file.size)}</span>
											{#if file.promoted_to}
												<span class="shrink-0 text-xs text-emerald-600" title={m.evidence()}>
													<i class="fa-solid fa-circle-check"></i>
												</span>
											{/if}
											{#if !disabled && onRemoveAttachment}
												<button
													type="button"
													class="shrink-0 text-surface-400 hover:text-error-500"
													aria-label={m.delete()}
													onclick={() => onRemoveAttachment?.(urn, file.id)}
												>
													<i class="fa-solid fa-xmark"></i>
												</button>
											{/if}
										</li>
									{/each}
								</ul>
							{/if}
							{#if onUpload && !disabled && files.length >= fileLimit}
								<p class="text-xs text-surface-400">
									{m.fileLimitReached({ count: fileLimit })}
								</p>
							{:else if onUpload && !disabled}
								<label
									class="flex w-fit cursor-pointer items-center gap-2 rounded-base border border-surface-300-700 bg-surface-100-900 px-3 py-2 text-sm shadow-sm hover:bg-surface-200-800"
								>
									{#if uploading[urn]}
										<i class="fa-solid fa-spinner fa-spin"></i>
									{:else}
										<i class="fa-solid fa-arrow-up-from-bracket"></i>
									{/if}
									<span>{m.addFile()}</span>
									<input
										type="file"
										class="hidden"
										multiple={question.config?.multiple ?? false}
										accept={question.config?.accept || undefined}
										disabled={uploading[urn]}
										onchange={(e) => handleFiles(urn, e.currentTarget)}
									/>
								</label>
							{:else if !files.length}
								<p class="text-xs italic text-surface-400">{m.uploadUnavailableHere()}</p>
							{/if}
							{#if uploadError[urn]}
								<p class="text-xs text-error-500">{uploadError[urn]}</p>
							{/if}
						</div>
					{/if}
					{@render note?.(urn)}
				</li>
			{/if}
		{/each}
	</ul>

	{#if helpText}
		<p class="text-sm text-surface-600-400">{helpText}</p>
	{/if}
</div>
