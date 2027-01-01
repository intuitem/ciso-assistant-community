<script lang="ts">
	import Select from '../Select.svelte';
	import FolderTreeSelect from '../FolderTreeSelect.svelte';
	import NumberField from '../NumberField.svelte';
	import TextField from '../TextField.svelte';
	import TextArea from '../TextArea.svelte';
	import { m } from '#paraglide/messages.js';
	import type { CacheLock, ModelInfo } from '#lib/utils/types.js';
	import type { SuperForm } from 'sveltekit-superforms';
	import { Accordion } from '@skeletonlabs/skeleton-svelte';
	import { tick, untrack } from 'svelte';
	import Checkbox from '#lib/components/Forms/Checkbox.svelte';
	import RadioGroup from '../RadioGroup.svelte';
	import { page } from '$app/state';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { LOCALE_MAP, language, defaultLangLabels, toCamelCase } from '#lib/utils/locales.js';
	import { setLocale } from '#paraglide/runtime.js';
	import { refreshAll } from '$app/navigation';
	import type { DateFormatPreference } from '#lib/utils/datetime.js';
	import { getModalStore, type ModalSettings } from '#lib/components/Modals/stores.js';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import ScoreScaleEditor from '#lib/components/ComplianceAssessment/ScoreScaleEditor.svelte';

	// The backend always returns a value; this only covers a missing one.
	const ORGANISATION_SCALE_FALLBACK = {
		score_scale_preset: '0-5',
		min_score: 0,
		max_score: 5,
		scores_definition: []
	};

	interface Props {
		form: SuperForm<any>;
		model: ModelInfo;
		cacheLocks?: Record<string, CacheLock>;
		formDataCache?: Record<string, any>;
	}

	let { form, model, cacheLocks = {} }: Props = $props();
	let formDataCache = $state({});

	const formStore = form.form;
	const formErrors = form.errors;
	const tainted = form.tainted;

	// Public RFC 3161 TSAs whose roots verify out of the box (EU trusted list
	// for the qualified one, the common CA bundles for the others).
	const TSA_PRESETS = [
		{ value: 'http://timestamp.sectigo.com/qualified', label: 'Sectigo (eIDAS qualified)' },
		{ value: 'http://timestamp.digicert.com', label: 'DigiCert' },
		{ value: 'http://timestamp.globalsign.com/tsa/r6advanced1', label: 'GlobalSign' },
		{ value: 'http://timestamp.sectigo.com', label: 'Sectigo' },
		{ value: 'https://freetsa.org/tsr', label: 'FreeTSA' }
	];
	const TSA_CUSTOM = 'custom';
	const tsaChoiceFor = (url: string) =>
		!url ? '' : TSA_PRESETS.some((p) => p.value === url) ? url : TSA_CUSTOM;
	let tsaChoice = $state(tsaChoiceFor($formStore.tsa_url));
	// Follow the form when it is reloaded under the selector (refreshAll).
	$effect(() => {
		const url = $formStore.tsa_url;
		if (untrack(() => tsaChoice) !== TSA_CUSTOM && url !== untrack(() => tsaChoice))
			tsaChoice = tsaChoiceFor(url);
	});
	// A server error on the URL renders inside Workflows: open it.
	$effect(() => {
		if ($formErrors.tsa_url && !untrack(() => openAccordionItems).includes('workflows'))
			openAccordionItems = [...untrack(() => openAccordionItems), 'workflows'];
	});
	function chooseTsa(choice: string) {
		tsaChoice = choice;
		if (choice !== TSA_CUSTOM) $formStore.tsa_url = choice;
	}
	// The browser blocks Save on the required URL without a word while its
	// section is closed: open it, then show the message.
	async function revealTsaUrl(event: Event) {
		if (openAccordionItems.includes('workflows')) return;
		openAccordionItems = [...openAccordionItems, 'workflows'];
		await tick();
		(event.target as HTMLInputElement).reportValidity();
	}
	const modalStore = getModalStore();
	const toastStore = getToastStore();

	let ollamaModels = $state<{ label: string; value: string }[]>([]);
	let ollamaModelsLoading = $state(false);

	async function fetchOllamaModels() {
		ollamaModelsLoading = true;
		try {
			const res = await fetch('/fe-api/chat/ollama-models');
			if (res.ok) {
				const data = await res.json();
				ollamaModels = (data.models || []).map((m: { name: string }) => ({
					label: m.name,
					value: m.name
				}));
			}
		} catch {
			// Ollama not reachable — leave empty, text field fallback
		}
		ollamaModelsLoading = false;
	}

	let flipVertically = $derived(formDataCache['risk_matrix_flip_vertical'] ?? false);

	let xAxis = $derived(formDataCache['risk_matrix_swap_axes'] ? 'probability' : 'impact');
	let yAxis = $derived(formDataCache['risk_matrix_swap_axes'] ? 'impact' : 'probability');
	let xAxisLabel = $derived(safeTranslate(`${xAxis}${$formStore.risk_matrix_labels ?? 'ISO'}`));
	let yAxisLabel = $derived(safeTranslate(`${yAxis}${$formStore.risk_matrix_labels ?? 'ISO'}`));

	let horizontalAxisPos = $derived(flipVertically ? 'top-8' : 'bottom-8');
	let horizontalLabelPos = $derived(flipVertically ? 'top-2' : 'bottom-2');

	// Model labels come from Django in English; prefer the frontend translation.
	const autoRefIdDefaults = $derived(
		(
			(page.data?.generalSettings?.auto_ref_id_defaults ?? []) as {
				model: string;
				label: string;
				prefix: string;
			}[]
		)
			.map((d) => {
				const key = toCamelCase(d.label);
				const translated = safeTranslate(key);
				return { ...d, label: translated === key ? d.label : translated };
			})
			.sort((a, b) => a.label.localeCompare(b.label))
	);

	let openAccordionItems = $state<string[]>([]);

	// Track original currency for change detection
	let originalCurrency = $state($formStore.currency);
	let conversionRateValue = $state('1.0');

	let forceLanguageInProgress = $state(false);
	let forceDateFormatInProgress = $state(false);

	const dateFormatOptions: { value: DateFormatPreference; label: string }[] = [
		{ value: 'auto', label: m.dateFormatAuto() },
		{ value: 'iso', label: m.dateFormatIso() },
		{ value: 'ddmmyyyy', label: m.dateFormatDdmmyyyy() },
		{ value: 'mmddyyyy', label: m.dateFormatMmddyyyy() },
		{ value: 'long_dmy', label: m.dateFormatLongDmy() },
		{ value: 'long_mdy', label: m.dateFormatLongMdy() }
	];

	function handleForceDateFormat() {
		const firstModal: ModalSettings = {
			type: 'confirm',
			title: m.forceDateFormatConfirmTitle(),
			body: m.forceDateFormatConfirmBody(),
			response: (confirmed: boolean) => {
				if (!confirmed) return;
				const secondModal: ModalSettings = {
					type: 'confirm',
					title: m.forceDateFormatFinalConfirmTitle(),
					body: m.forceDateFormatFinalConfirmBody(),
					response: async (confirmed2: boolean) => {
						if (!confirmed2) return;
						forceDateFormatInProgress = true;
						try {
							const res = await fetch('/settings/force-date-format', {
								method: 'POST',
								headers: { 'Content-Type': 'application/json' }
							});
							const data = await res.json();
							if (res.ok) {
								toastStore.trigger({
									message: m.forceDateFormatSuccess(),
									preset: 'success'
								});
								await refreshAll();
							} else {
								toastStore.trigger({
									message: data.error ? safeTranslate(data.error) : m.forceDateFormatFailed(),
									preset: 'error'
								});
							}
						} finally {
							forceDateFormatInProgress = false;
						}
					}
				};
				modalStore.trigger(secondModal);
			}
		};
		modalStore.trigger(firstModal);
	}

	let backfillRefIdsInProgress = $state(false);
	const autoRefIdTainted = $derived(
		Boolean($tainted?.auto_ref_id || $tainted?.auto_ref_id_prefixes)
	);

	function handleBackfillRefIds() {
		modalStore.trigger({
			type: 'confirm',
			title: m.backfillRefIdsConfirmTitle(),
			body: m.backfillRefIdsConfirmBody(),
			response: async (confirmed: boolean) => {
				if (!confirmed) return;
				backfillRefIdsInProgress = true;
				try {
					const res = await fetch('/settings/backfill-ref-ids', {
						method: 'POST',
						headers: { 'Content-Type': 'application/json' }
					});
					const data = await res.json();
					toastStore.trigger(
						res.ok
							? {
									message: m.backfillRefIdsSuccess({ count: data.updated ?? 0 }),
									preset: 'success'
								}
							: {
									message: data.error ? safeTranslate(data.error) : m.backfillRefIdsFailed(),
									preset: 'error'
								}
					);
				} catch {
					toastStore.trigger({ message: m.backfillRefIdsFailed(), preset: 'error' });
				} finally {
					backfillRefIdsInProgress = false;
				}
			}
		});
	}

	function handleForceLanguage() {
		const firstModal: ModalSettings = {
			type: 'confirm',
			title: m.forceLanguageConfirmTitle(),
			body: m.forceLanguageConfirmBody(),
			response: (confirmed: boolean) => {
				if (!confirmed) return;
				const secondModal: ModalSettings = {
					type: 'confirm',
					title: m.forceLanguageFinalConfirmTitle(),
					body: m.forceLanguageFinalConfirmBody(),
					response: async (confirmed2: boolean) => {
						if (!confirmed2) return;
						forceLanguageInProgress = true;
						try {
							const res = await fetch('/settings/force-language', {
								method: 'POST',
								headers: { 'Content-Type': 'application/json' }
							});
							const data = await res.json();
							if (res.ok) {
								toastStore.trigger({
									message: m.forceLanguageSuccess(),
									preset: 'success'
								});
								if (data.language) {
									setLocale(data.language);
								}
							} else {
								toastStore.trigger({
									message: data.error ? safeTranslate(data.error) : m.forceLanguageFailed(),
									preset: 'error'
								});
							}
						} finally {
							forceLanguageInProgress = false;
						}
					}
				};
				modalStore.trigger(secondModal);
			}
		};
		modalStore.trigger(firstModal);
	}

	function handleCurrencyChange(newCurrency: string) {
		if (originalCurrency && originalCurrency !== newCurrency) {
			// Show modal to ask for conversion rate
			const modal: ModalSettings = {
				type: 'prompt',
				title: m.currencyConversionRate?.() || 'Currency Conversion Rate',
				body: `Converting from ${originalCurrency} to ${newCurrency}. Enter conversion rate (default: 1.0):`,
				value: '1.0',
				valueAttr: {
					type: 'text',
					pattern: '[0-9]+([\\.][0-9]+)?',
					required: true,
					placeholder: '1.0'
				},
				response: (rate: string | false) => {
					if (rate !== false && rate !== null && rate !== '') {
						// Validate it's a valid number
						const n = Number(rate);
						if (Number.isFinite(n) && n > 0) {
							conversionRateValue = rate.toString();
							// Accept change
							originalCurrency = newCurrency;
						} else {
							// Revert currency change
							$formStore.currency = originalCurrency;
							conversionRateValue = '1.0';
						}
					} else {
						// User cancelled - revert currency
						$formStore.currency = originalCurrency;
						conversionRateValue = '1.0';
					}
				}
			};
			modalStore.trigger(modal);
		} else {
			// No currency change, reset conversion rate
			conversionRateValue = '1.0';
		}
	}
</script>

<!-- Hidden input to send conversion_rate with the form -->
<input type="hidden" name="conversion_rate" value={conversionRateValue} />

<Accordion
	value={openAccordionItems}
	onValueChange={(e) => (openAccordionItems = e.value)}
	multiple
>
	<Accordion.Item value="language">
		<Accordion.ItemTrigger class="flex w-full items-center cursor-pointer">
			<i class="fa-solid fa-language mr-2"></i><span class="flex-1 text-left"
				>{m.languageSettings()}</span
			>
			<Accordion.ItemIndicator
				class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90"
			>
				<svg xmlns="http://www.w3.org/2000/svg" width="14px" height="14px" viewBox="0 0 448 512">
					<path
						d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
					></path>
				</svg>
			</Accordion.ItemIndicator>
		</Accordion.ItemTrigger>
		<Accordion.ItemContent>
			<div class="p-4 space-y-4">
				<Select
					{form}
					field="default_language"
					options={(model.selectOptions?.['default_language'] ?? []).map(
						(opt: { label: string; value: string }) => ({
							value: opt.value,
							label: `${defaultLangLabels[opt.value] ?? opt.value} (${language[LOCALE_MAP[opt.value]?.name] ?? opt.label})`
						})
					)}
					label={m.defaultLanguage()}
					helpText={m.defaultLanguageHelpText()}
				/>
				<hr class="my-2" />
				<p class="text-sm text-surface-600-400">{m.forceLanguageHelpText()}</p>
				{#if $tainted?.default_language}
					<p class="text-sm text-warning-700-300">{m.saveSettingsBeforeForcing()}</p>
				{/if}
				<button
					type="button"
					class="btn preset-filled-warning-500 text-sm"
					onclick={handleForceLanguage}
					disabled={forceLanguageInProgress || Boolean($tainted?.default_language)}
				>
					<i class="fa-solid fa-users mr-2"></i>
					{m.forceLanguageForAllUsers()}
				</button>
			</div>
		</Accordion.ItemContent>
	</Accordion.Item>
	<Accordion.Item value="dateFormat">
		<Accordion.ItemTrigger class="flex w-full items-center cursor-pointer">
			<i class="fa-solid fa-calendar-days mr-2"></i><span class="flex-1 text-left"
				>{m.dateFormatSettings()}</span
			>
			<Accordion.ItemIndicator
				class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90"
			>
				<svg xmlns="http://www.w3.org/2000/svg" width="14px" height="14px" viewBox="0 0 448 512">
					<path
						d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
					></path>
				</svg>
			</Accordion.ItemIndicator>
		</Accordion.ItemTrigger>
		<Accordion.ItemContent>
			<div class="p-4 space-y-4">
				<Select
					{form}
					field="default_date_format"
					options={dateFormatOptions}
					label={m.defaultDateFormat()}
					helpText={m.defaultDateFormatHelpText()}
					translateOptions={false}
				/>
				<hr class="my-2" />
				<p class="text-sm text-surface-600-400">{m.forceDateFormatHelpText()}</p>
				{#if $tainted?.default_date_format}
					<p class="text-sm text-warning-700-300">{m.saveSettingsBeforeForcing()}</p>
				{/if}
				<button
					type="button"
					class="btn preset-filled-warning-500 text-sm"
					onclick={handleForceDateFormat}
					disabled={forceDateFormatInProgress || Boolean($tainted?.default_date_format)}
				>
					<i class="fa-solid fa-users mr-2"></i>
					{m.forceDateFormatForAllUsers()}
				</button>
				<hr class="my-2" />
				<Select
					{form}
					field="report_timezone"
					options={model.selectOptions?.['report_timezone'] ?? []}
					label={m.reportTimezone()}
					helpText={m.reportTimezoneHelpText()}
					translateOptions={false}
					disableDoubleDash
				/>
			</div>
		</Accordion.ItemContent>
	</Accordion.Item>
	<Accordion.Item value="workspace">
		<Accordion.ItemTrigger class="flex w-full items-center cursor-pointer">
			<i class="fa-solid fa-compass mr-2"></i><span class="flex-1 text-left"
				>{m.workspaceSettings()}</span
			>
			<Accordion.ItemIndicator
				class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90"
			>
				<svg xmlns="http://www.w3.org/2000/svg" width="14px" height="14px" viewBox="0 0 448 512">
					<path
						d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
					></path>
				</svg>
			</Accordion.ItemIndicator>
		</Accordion.ItemTrigger>
		<Accordion.ItemContent>
			<div class="p-4 space-y-4">
				<Select
					{form}
					field="default_landing"
					options={[
						{ label: m.analytics(), value: 'analytics' },
						{ label: m.respondentMode(), value: 'respondent' },
						{ label: m.portals(), value: 'portal' }
					]}
					label={m.defaultLanding()}
					helpText={m.defaultLandingHelpText()}
				/>
				<Checkbox
					{form}
					field="personal_folders"
					label={m.personalFolders()}
					helpText={m.personalFoldersDescription()}
				/>
				<FolderTreeSelect
					{form}
					field="personal_folders_parent"
					contentTypes={['DO', 'GL']}
					writePermission={null}
					nullable
					label={m.personalFoldersParent()}
					helpText={m.personalFoldersParentHelpText()}
				/>
				<Checkbox
					{form}
					field="show_get_started"
					label={m.showGetStartedButton()}
					helpText={m.showGetStartedButtonHelpText()}
				/>
				<Checkbox
					{form}
					field="use_risk_category_label"
					label={m.settingsUseRiskCategoryLabel()}
					helpText={m.settingsUseRiskCategoryLabelHelpText()}
				/>
				<Select
					{form}
					field="quick_form_answering_mode"
					disableDoubleDash
					options={[
						{ label: m.answeringModeClassic(), value: 'classic' },
						{ label: m.answeringModeModern(), value: 'modern' }
					]}
					label={m.quickFormAnsweringMode()}
					helpText={m.quickFormAnsweringModeHelpText()}
				/>
				<Checkbox
					{form}
					field="auto_ref_id"
					label={m.autoRefId()}
					helpText={m.autoRefIdHelpText()}
				/>
				{#if $formStore.auto_ref_id}
					<div class="space-y-2">
						<p class="text-sm font-semibold">{m.autoRefIdPrefixes()}</p>
						<p class="text-sm text-surface-600">{m.autoRefIdPrefixesHelpText()}</p>
						<table class="table text-sm">
							<thead>
								<tr>
									<th>{m.objectType()}</th>
									<th>{m.defaultPrefix()}</th>
									<th>{m.customPrefix()}</th>
								</tr>
							</thead>
							<tbody>
								{#each autoRefIdDefaults as { model: modelName, label, prefix } (modelName)}
									<tr>
										<td>{label}</td>
										<td class="font-mono">{prefix}</td>
										<td>
											<input
												class="input font-mono w-32 placeholder:text-surface-400"
												maxlength="8"
												pattern="[A-Za-z0-9_\-]*"
												aria-label="{label}: {m.customPrefix()}"
												placeholder={prefix}
												value={$formStore.auto_ref_id_prefixes?.[modelName] ?? ''}
												oninput={(e) =>
													form.form.update((d) => ({
														...d,
														auto_ref_id_prefixes: {
															...(d.auto_ref_id_prefixes ?? {}),
															[modelName]: e.currentTarget.value.trim()
														}
													}))}
											/>
										</td>
									</tr>
								{/each}
							</tbody>
						</table>
						<hr class="my-2" />
						<p class="text-sm text-surface-600-400">{m.backfillRefIdsHelpText()}</p>
						{#if autoRefIdTainted}
							<p class="text-sm text-warning-700-300">{m.saveSettingsBeforeForcing()}</p>
						{/if}
						<button
							type="button"
							class="btn preset-filled-warning-500 text-sm"
							onclick={handleBackfillRefIds}
							disabled={backfillRefIdsInProgress || autoRefIdTainted}
						>
							<i class="fa-solid fa-hashtag mr-2"></i>
							{m.backfillRefIds()}
						</button>
					</div>
				{/if}
				<TextField
					{form}
					field="default_packager"
					maxlength={32}
					label={m.defaultPackager()}
					helpText={m.defaultPackagerHelpText()}
				/>
			</div>
		</Accordion.ItemContent>
	</Accordion.Item>
	<Accordion.Item value="notifications">
		<Accordion.ItemTrigger class="flex w-full items-center cursor-pointer">
			<i class="fa-solid fa-bell mr-2"></i><span class="flex-1 text-left"
				>{m.settingsNotifications()}</span
			>
			<Accordion.ItemIndicator
				class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90"
			>
				<svg xmlns="http://www.w3.org/2000/svg" width="14px" height="14px" viewBox="0 0 448 512">
					<path
						d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
					></path>
				</svg>
			</Accordion.ItemIndicator>
		</Accordion.ItemTrigger>
		<Accordion.ItemContent>
			<div class="p-4">
				<Checkbox
					{form}
					field="notifications_enable_mailing"
					label={m.settingsNotificationsMail()}
				/>
			</div>
		</Accordion.ItemContent>
	</Accordion.Item>
	<Accordion.Item value="assets">
		<Accordion.ItemTrigger class="flex w-full items-center cursor-pointer">
			<i class="fa-solid fa-gem mr-2"></i><span class="flex-1 text-left">{m.assets()}</span>
			<Accordion.ItemIndicator
				class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90"
			>
				<svg xmlns="http://www.w3.org/2000/svg" width="14px" height="14px" viewBox="0 0 448 512">
					<path
						d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
					></path>
				</svg>
			</Accordion.ItemIndicator>
		</Accordion.ItemTrigger>
		<Accordion.ItemContent>
			<div class="p-4">
				<Select
					{form}
					field="security_objective_scale"
					cacheLock={cacheLocks['security_objective_scale']}
					bind:cachedValue={formDataCache['security_objective_scale']}
					options={model.selectOptions['security_objective_scale']}
					helpText={m.securityObjectiveScaleHelpText()}
					label={m.securityObjectiveScale()}
				/>
			</div>
		</Accordion.ItemContent>
	</Accordion.Item>
	<Accordion.Item value="audits">
		<Accordion.ItemTrigger class="flex w-full items-center cursor-pointer">
			<i class="fa-solid fa-list-check mr-2"></i><span class="flex-1 text-left"
				>{m.complianceAssessments()}</span
			>
			<Accordion.ItemIndicator
				class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90"
			>
				<svg xmlns="http://www.w3.org/2000/svg" width="14px" height="14px" viewBox="0 0 448 512">
					<path
						d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
					></path>
				</svg>
			</Accordion.ItemIndicator>
		</Accordion.ItemTrigger>
		<Accordion.ItemContent>
			<div class="p-4 space-y-4">
				<ScoreScaleEditor
					value={$formStore.organisation_score_scale ?? ORGANISATION_SCALE_FALLBACK}
					onChange={(value) => form.form.update((d) => ({ ...d, organisation_score_scale: value }))}
					helpText={m.organisationScoreScaleHelpText()}
				/>
				<Checkbox
					{form}
					field="disable_partially_compliant_result"
					label={m.disablePartiallyCompliantResult()}
					helpText={m.disablePartiallyCompliantResultHelpText()}
				/>
				<Checkbox
					{form}
					field="documentation_score_first"
					label={m.documentationScoreFirst()}
					helpText={m.documentationScoreFirstHelpText()}
				/>
				{#if page.data.featureflags?.audit_tree_inheritance}
					<Select
						{form}
						field="audit_tree_aggregation_strategy"
						options={[
							{ label: m.auditTreeAggregationNone(), value: 'none' },
							{ label: m.auditTreeAggregationParentWins(), value: 'parent_wins' },
							{ label: m.auditTreeAggregationChildWins(), value: 'child_wins' },
							{ label: m.auditTreeAggregationBestCase(), value: 'best_case' },
							{ label: m.auditTreeAggregationWorstCase(), value: 'worst_case' }
						]}
						label={m.auditTreeAggregationStrategy()}
						helpText={m.auditTreeAggregationStrategyHelpText()}
					/>
				{/if}
			</div>
		</Accordion.ItemContent>
	</Accordion.Item>
	<Accordion.Item value="riskMatrix">
		<Accordion.ItemTrigger class="flex w-full items-center cursor-pointer">
			<i class="fa-solid fa-table-cells-large mr-2"></i><span class="flex-1 text-left"
				>{m.settingsRiskMatrix()}</span
			>
			<Accordion.ItemIndicator
				class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90"
			>
				<svg xmlns="http://www.w3.org/2000/svg" width="14px" height="14px" viewBox="0 0 448 512">
					<path
						d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
					></path>
				</svg>
			</Accordion.ItemIndicator>
		</Accordion.ItemTrigger>
		<Accordion.ItemContent>
			<div class="p-4 flex flex-row gap-4">
				<div class="flex flex-col flex-1 space-y-4">
					<Checkbox
						{form}
						field="interface_agg_scenario_matrix"
						label={m.settingsAggregateMatrix()}
					/>
					<Checkbox
						{form}
						field="risk_matrix_swap_axes"
						label={m.settingsRiskMatrixSwapAxes()}
						helpText={m.settingsRiskMatrixSwapAxesHelpText()}
						bind:cachedValue={formDataCache['risk_matrix_swap_axes']}
					/>
					<Checkbox
						{form}
						field="risk_matrix_flip_vertical"
						label={m.settingsRiskMatrixFlipVertical()}
						helpText={m.settingsRiskMatrixFlipVerticalHelpText()}
						bind:cachedValue={formDataCache['risk_matrix_flip_vertical']}
					/>
					<RadioGroup
						possibleOptions={[
							{ label: m.iso27005(), value: 'ISO' },
							{ label: m.ebiosRM(), value: 'EBIOS' }
						]}
						{form}
						key="value"
						labelKey="label"
						field="risk_matrix_labels"
						ariaLabel={m.settingsRiskMatrixLabels()}
					/>
				</div>
				<div class="flex-1">
					<div class="relative w-full h-64 max-w-md bg-surface-50-950 rounded-lg shadow-md p-4">
						<!-- Point d’origine -->
						<div
							class={`absolute ${horizontalAxisPos} left-8 w-2 h-2 bg-surface-900-100 rounded-full`}
						></div>

						<!-- Axe horizontal -->
						<div
							class={`absolute ${horizontalAxisPos} left-8 w-4/5 h-0.5 bg-surface-900-100`}
						></div>

						<!-- Label axe horizontal -->
						<div
							class={`absolute ${horizontalLabelPos} left-1/2 transform -translate-x-1/2 text-center`}
						>
							<span class="font-medium">{xAxisLabel}</span>
						</div>

						<!-- Axe vertical -->
						<div
							class={`absolute ${horizontalAxisPos} left-8 w-0.5 h-4/5 bg-surface-900-100`}
						></div>

						<!-- Label axe vertical -->
						<div class="absolute top-1/2 left-4 transform -translate-y-1/2 -rotate-90 origin-left">
							<span class="font-medium">{yAxisLabel}</span>
						</div>
					</div>
				</div>
			</div>
		</Accordion.ItemContent>
	</Accordion.Item>
	<Accordion.Item value="ebiosRadar">
		<Accordion.ItemTrigger class="flex w-full items-center cursor-pointer">
			<i class="fa-solid fa-gopuram mr-2"></i><span class="flex-1 text-left"
				>{m.ebiosRadarParameters()}</span
			>
			<Accordion.ItemIndicator
				class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90"
			>
				<svg xmlns="http://www.w3.org/2000/svg" width="14px" height="14px" viewBox="0 0 448 512">
					<path
						d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
					></path>
				</svg>
			</Accordion.ItemIndicator>
		</Accordion.ItemTrigger>
		<Accordion.ItemContent>
			<div class="p-4 space-y-4">
				<NumberField
					{form}
					field="ebios_radar_green_zone_radius"
					label={m.greenZoneRadius()}
					min={0.1}
					max={16}
					step={0.1}
					cacheLock={cacheLocks['ebios_radar_green_zone_radius']}
					bind:cachedValue={formDataCache['ebios_radar_green_zone_radius']}
				/>
				<NumberField
					{form}
					field="ebios_radar_yellow_zone_radius"
					label={m.yellowZoneRadius()}
					min={0.5}
					max={16}
					step={0.1}
					cacheLock={cacheLocks['ebios_radar_yellow_zone_radius']}
					bind:cachedValue={formDataCache['ebios_radar_yellow_zone_radius']}
				/>
				<NumberField
					{form}
					field="ebios_radar_red_zone_radius"
					label={m.redZoneRadius()}
					min={1}
					max={16}
					step={0.1}
					cacheLock={cacheLocks['ebios_radar_red_zone_radius']}
					bind:cachedValue={formDataCache['ebios_radar_red_zone_radius']}
				/>
			</div>
		</Accordion.ItemContent>
	</Accordion.Item>
	<Accordion.Item value="financial">
		<Accordion.ItemTrigger class="flex w-full items-center cursor-pointer">
			<i class="fa-solid fa-coins mr-2"></i><span class="flex-1 text-left"
				>{m.financialSettings()}</span
			>
			<Accordion.ItemIndicator
				class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90"
			>
				<svg xmlns="http://www.w3.org/2000/svg" width="14px" height="14px" viewBox="0 0 448 512">
					<path
						d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
					></path>
				</svg>
			</Accordion.ItemIndicator>
		</Accordion.ItemTrigger>
		<Accordion.ItemContent>
			<div class="p-4 space-y-4">
				<Select
					{form}
					field="currency"
					options={[
						{ label: 'Euro (€)', value: '€' },
						{ label: 'US Dollar ($)', value: '$' },
						{ label: 'British Pound (£)', value: '£' },
						{ label: 'Japanese Yen (¥)', value: '¥' },
						{ label: 'Chinese Yuan (CN¥)', value: 'CN¥' },
						{ label: 'Indian Rupee (₹)', value: '₹' },
						{ label: 'South Korean Won (₩)', value: '₩' },
						{ label: 'Canadian Dollar (C$)', value: 'C$' },
						{ label: 'Australian Dollar (A$)', value: 'A$' },
						{ label: 'New Zealand Dollar (NZ$)', value: 'NZ$' },
						{ label: 'Swiss Franc (CHF)', value: 'CHF' },
						{ label: 'Singapore Dollar (S$)', value: 'S$' },
						{ label: 'Hong Kong Dollar (HK$)', value: 'HK$' },
						{ label: 'Swedish Krona (SEK)', value: 'SEK' },
						{ label: 'Norwegian Krone (NOK)', value: 'NOK' },
						{ label: 'Danish Krone (DKK)', value: 'DKK' },
						{ label: 'Brazilian Real (R$)', value: 'R$' },
						{ label: 'Mexican Peso (MX$)', value: 'MX$' },
						{ label: 'South African Rand (ZAR)', value: 'ZAR' },
						{ label: 'Turkish Lira (₺)', value: '₺' },
						{ label: 'Polish Złoty (PLN)', value: 'PLN' },
						{ label: 'Taiwan Dollar (NT$)', value: 'NT$' },
						{ label: 'Thai Baht (฿)', value: '฿' },
						{ label: 'Malaysian Ringgit (MYR)', value: 'MYR' },
						{ label: 'Ukrainian Hryvnia (₴)', value: '₴' },
						{ label: 'CFP Franc (XPF)', value: 'XPF' }
					]}
					label={m.currency()}
					helpText={m.currencyHelpText()}
					onchange={(e) => handleCurrencyChange(e.target.value)}
				/>
				<NumberField
					{form}
					field="daily_rate"
					label={m.dailyRate()}
					helpText={m.dailyRateHelpText()}
					min={0}
					step={1}
				/>
			</div>
		</Accordion.ItemContent>
	</Accordion.Item>
	<Accordion.Item value="mappings">
		<Accordion.ItemTrigger class="flex w-full items-center cursor-pointer">
			<i class="fa-solid fa-diagram-project mr-2"></i><span class="flex-1 text-left"
				>{m.requirementMappingSets()}</span
			>
			<Accordion.ItemIndicator
				class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90"
			>
				<svg xmlns="http://www.w3.org/2000/svg" width="14px" height="14px" viewBox="0 0 448 512">
					<path
						d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
					></path>
				</svg>
			</Accordion.ItemIndicator>
		</Accordion.ItemTrigger>
		<Accordion.ItemContent>
			<div class="p-4">
				<NumberField
					{form}
					field="mapping_max_depth"
					label={m.mappingMaxDepth()}
					helpText={m.mappingMaxDepthHelpText()}
					min={2}
					max={5}
					step={1}
				/>
			</div>
		</Accordion.ItemContent>
	</Accordion.Item>
	<Accordion.Item value="workflows">
		<Accordion.ItemTrigger class="flex w-full items-center cursor-pointer">
			<i class="fa-solid fa-code-branch mr-2"></i><span class="flex-1 text-left"
				>{m.workflows()}</span
			>
			<Accordion.ItemIndicator
				class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90"
			>
				<svg xmlns="http://www.w3.org/2000/svg" width="14px" height="14px" viewBox="0 0 448 512">
					<path
						d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
					></path>
				</svg>
			</Accordion.ItemIndicator>
		</Accordion.ItemTrigger>
		<Accordion.ItemContent>
			<div class="p-4">
				<Checkbox
					{form}
					field="allow_self_validation"
					label={m.allowSelfValidation()}
					helpText={m.allowSelfValidationHelpText()}
				/>
				<Checkbox
					{form}
					field="allow_same_validation_approver"
					label={m.allowSameValidationApprover()}
					helpText={m.allowSameValidationApproverHelpText()}
				/>
				<Checkbox
					{form}
					field="evidence_four_eyes"
					label={m.evidenceFourEyes()}
					helpText={m.evidenceFourEyesHelpText()}
				/>
				<div>
					<label class="text-sm font-semibold" for="tsa-choice">{m.tsaUrl()}</label>
					{#if tsaChoice !== TSA_CUSTOM}
						{#each $formErrors.tsa_url ?? [] as error}
							<p class="text-error-500 text-xs font-medium">{error}</p>
						{/each}
					{/if}
					<select
						id="tsa-choice"
						class="select"
						data-testid="form-input-tsa-choice"
						value={tsaChoice}
						onchange={(e) => chooseTsa(e.currentTarget.value)}
					>
						<option value="">{m.tsaOff()}</option>
						{#each TSA_PRESETS as preset}
							<option value={preset.value}>{preset.label}</option>
						{/each}
						<option value={TSA_CUSTOM}>{m.tsaCustom()}</option>
					</select>
					<p class="text-sm text-surface-600-400">{m.tsaUrlHelpText()}</p>
				</div>
				{#if tsaChoice === TSA_CUSTOM}
					<div oninvalidcapture={revealTsaUrl}>
						<TextField {form} field="tsa_url" label={m.tsaCustomUrl()} required />
					</div>
				{/if}
				<Checkbox
					{form}
					field="auto_lock_overdue_assessments"
					label={m.autoLockOverdueAssessments()}
					helpText={m.autoLockOverdueAssessmentsHelpText()}
				/>
			</div>
		</Accordion.ItemContent>
	</Accordion.Item>
	<Accordion.Item value="security">
		<Accordion.ItemTrigger class="flex w-full items-center cursor-pointer">
			<i class="fa-solid fa-shield-halved mr-2"></i><span class="flex-1 text-left"
				>{m.security()}</span
			>
			<Accordion.ItemIndicator
				class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90"
			>
				<svg xmlns="http://www.w3.org/2000/svg" width="14px" height="14px" viewBox="0 0 448 512">
					<path
						d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
					></path>
				</svg>
			</Accordion.ItemIndicator>
		</Accordion.ItemTrigger>
		<Accordion.ItemContent>
			<div class="p-4 space-y-4">
				<Checkbox
					{form}
					field="show_warning_external_links"
					label={m.showWarningExternalLinks()}
					helpText={m.showWarningExternalLinksHelpText()}
				/>
				<Checkbox
					{form}
					field="enforce_mfa"
					label={m.enforceMfa()}
					helpText={m.enforceMfaHelpText()}
				/>
				<Checkbox
					{form}
					field="default_can_use_pat"
					label={m.defaultCanUsePat()}
					helpText={m.defaultCanUsePatHelpText()}
				/>
			</div>
		</Accordion.ItemContent>
	</Accordion.Item>
	{#if page.data.featureflags?.chat_mode !== undefined}
		<Accordion.Item value="chatAi">
			<Accordion.ItemTrigger
				class="flex w-full items-center cursor-pointer"
				onclick={fetchOllamaModels}
			>
				<i class="fa-solid fa-robot mr-2"></i><span class="flex-1 text-left"
					>{m.chatAiSettings()}</span
				>
				<Accordion.ItemIndicator
					class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90"
				>
					<svg xmlns="http://www.w3.org/2000/svg" width="14px" height="14px" viewBox="0 0 448 512">
						<path
							d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
						></path>
					</svg>
				</Accordion.ItemIndicator>
			</Accordion.ItemTrigger>
			<Accordion.ItemContent>
				<div class="p-4 space-y-4">
					<Select
						{form}
						field="llm_provider"
						options={[
							{ label: 'Ollama', value: 'ollama' },
							{ label: m.llmProviderOpenaiCompatible(), value: 'openai_compatible' }
						]}
						label={m.llmProvider()}
						helpText={m.llmProviderHelpText()}
					/>
					{#if $formStore.llm_provider === 'openai_compatible'}
						<TextField
							{form}
							field="openai_api_base"
							label={m.openaiApiBase()}
							helpText={m.openaiApiBaseHelpText()}
						/>
						<TextField
							{form}
							field="openai_model"
							label={m.openaiModel()}
							helpText={m.openaiModelHelpText()}
						/>
						<TextField
							{form}
							field="openai_api_key"
							label={m.openaiApiKey()}
							helpText={m.openaiApiKeyHelpText()}
							type="password"
						/>
					{:else}
						<TextField
							{form}
							field="ollama_base_url"
							label={m.ollamaBaseUrl()}
							helpText={m.ollamaBaseUrlHelpText()}
						/>
						{#if ollamaModels.length > 0}
							<Select
								{form}
								field="ollama_model"
								options={ollamaModels}
								label={m.ollamaModel()}
								helpText={m.ollamaModelHelpText()}
								translateOptions={false}
							/>
							<Select
								{form}
								field="ollama_embed_model"
								options={ollamaModels}
								label={m.ollamaEmbedModel()}
								helpText={m.ollamaEmbedModelHelpText()}
								translateOptions={false}
							/>
						{:else}
							<TextField
								{form}
								field="ollama_model"
								label={m.ollamaModel()}
								helpText={ollamaModelsLoading
									? 'Loading models from Ollama...'
									: m.ollamaModelHelpText()}
							/>
							<TextField
								{form}
								field="ollama_embed_model"
								label={m.ollamaEmbedModel()}
								helpText={ollamaModelsLoading
									? 'Loading models from Ollama...'
									: m.ollamaEmbedModelHelpText()}
							/>
						{/if}
					{/if}
					<Select
						{form}
						field="embedding_backend"
						options={[
							{ label: 'Sentence Transformers (local)', value: 'sentence-transformers' },
							{ label: 'Ollama', value: 'ollama' }
						]}
						label={m.embeddingBackend()}
						helpText={m.embeddingBackendHelpText()}
					/>
					<TextArea
						{form}
						field="chat_system_prompt"
						label={m.chatSystemPrompt()}
						helpText={m.chatSystemPromptHelpText()}
					/>
					<Checkbox
						{form}
						field="chat_temperature_enabled"
						label={m.chatTemperatureEnabled()}
						helpText={m.chatTemperatureEnabledHelpText()}
					/>
					{#if $formStore.chat_temperature_enabled}
						<NumberField
							{form}
							field="chat_temperature"
							label={m.chatTemperature()}
							helpText={m.chatTemperatureHelpText()}
							min={0}
							max={2}
							step={0.1}
						/>
					{/if}
				</div>
			</Accordion.ItemContent>
		</Accordion.Item>
	{/if}
	<Accordion.Item value="assignments">
		<Accordion.ItemTrigger class="flex w-full items-center cursor-pointer">
			<i class="fa-solid fa-clipboard-user mr-2"></i><span class="flex-1 text-left"
				>{m.assignmentSettings()}</span
			>
			<Accordion.ItemIndicator
				class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90"
			>
				<svg xmlns="http://www.w3.org/2000/svg" width="14px" height="14px" viewBox="0 0 448 512">
					<path
						d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
					></path>
				</svg>
			</Accordion.ItemIndicator>
		</Accordion.ItemTrigger>
		<Accordion.ItemContent>
			<div class="p-4">
				<Checkbox
					{form}
					field="allow_assignments_to_entities"
					label={m.allowAssignmentsToEntities()}
					helpText={m.allowAssignmentsToEntitiesDescription()}
				/>
			</div>
		</Accordion.ItemContent>
	</Accordion.Item>
</Accordion>
