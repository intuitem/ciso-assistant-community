<script lang="ts">
	import { run } from 'svelte/legacy';

	import { setContext, onDestroy } from 'svelte';

	import SuperForm from '#lib/components/Forms/Form.svelte';
	import TextField from '#lib/components/Forms/TextField.svelte';
	import MarkdownField from '#lib/components/Forms/MarkdownField.svelte';
	import FolderTreeSelect from './FolderTreeSelect.svelte';
	import LoadingSpinner from '../utils/LoadingSpinner.svelte';

	import RiskAssessmentForm from './ModelForm/RiskAssessmentForm.svelte';
	import PerimeterForm from './ModelForm/PerimeterForm.svelte';
	import ThreatForm from './ModelForm/ThreatForm.svelte';
	import SecurityAdvisoryForm from './ModelForm/SecurityAdvisoryForm.svelte';
	import QuickFormResponseForm from './ModelForm/QuickFormResponseForm.svelte';
	import QuickFormPublicationForm from './ModelForm/QuickFormPublicationForm.svelte';
	import CWEForm from './ModelForm/CWEForm.svelte';
	import RiskScenarioForm from './ModelForm/RiskScenarioForm.svelte';
	import AppliedControlsPoliciesForm from './ModelForm/AppliedControlPolicyForm.svelte';
	import VulnerabilitiesForm from './ModelForm/VulnerabilitiesForm.svelte';
	import RiskAcceptancesForm from './ModelForm/RiskAcceptanceForm.svelte';
	import ValidationFlowForm from './ModelForm/ValidationFlowForm.svelte';
	import ReferenceControlsForm from './ModelForm/ReferenceControlForm.svelte';
	import EvidencesForm from './ModelForm/EvidenceForm.svelte';
	import ComplianceAssessmentsForm from './ModelForm/ComplianceAssessmentForm.svelte';
	import AssetsForm from './ModelForm/AssetForm.svelte';
	import RequirementAssessmentsForm from './ModelForm/RequirementAssessmentForm.svelte';
	import EntitiesForm from './ModelForm/EntityForm.svelte';
	import EntityAssessmentForm from './ModelForm/EntityAssessmentForm.svelte';
	import SolutionsForm from './ModelForm/SolutionForm.svelte';
	import ContractsForm from './ModelForm/ContractForm.svelte';
	import RepresentativesForm from './ModelForm/RepresentativeForm.svelte';
	import EntityScoreForm from './ModelForm/EntityScoreForm.svelte';
	import TierForm from './ModelForm/TierForm.svelte';
	import FrameworksForm from './ModelForm/FrameworkForm.svelte';
	import UsersForm from './ModelForm/UserForm.svelte';
	import TeamForm from './ModelForm/TeamForm.svelte';
	import SsoSettingsForm from './ModelForm/SsoSettingForm.svelte';
	import FolderForm from './ModelForm/FolderForm.svelte';
	import IdpGroupForm from './ModelForm/IdpGroupForm.svelte';
	import ServiceAccountForm from './ModelForm/ServiceAccountForm.svelte';
	import IdentityProviderForm from './ModelForm/IdentityProviderForm.svelte';
	import GeneralSettingsForm from './ModelForm/GeneralSettingForm.svelte';
	import FeatureFlagsSettingForm from './ModelForm/FeatureFlagsSettingForm.svelte';
	import VulnerabilitySlaSettingForm from './ModelForm/VulnerabilitySlaSettingForm.svelte';
	import SecIntelFeedsSettingForm from './ModelForm/SecIntelFeedsSettingForm.svelte';
	import ProcessingForm from './ModelForm/ProcessingForm.svelte';
	import PurposeForm from './ModelForm/PurposeForm.svelte';
	import PersonalDataForm from './ModelForm/PersonalDataForm.svelte';
	import DataSubjectForm from './ModelForm/DataSubjectForm.svelte';
	import DataRecipientForm from './ModelForm/DataRecipientForm.svelte';
	import DataContractorForm from './ModelForm/DataContractorForm.svelte';
	import DataTransferForm from './ModelForm/DataTransferForm.svelte';
	import RightRequestForm from './ModelForm/RightRequestForm.svelte';
	import DataBreachForm from './ModelForm/DataBreachForm.svelte';
	import EbiosRmForm from './ModelForm/EbiosRmForm.svelte';
	import FearedEventForm from './ModelForm/FearedEventForm.svelte';
	import RoToForm from './ModelForm/RoToForm.svelte';
	import StakeholderForm from './ModelForm/StakeholderForm.svelte';
	import AttackPathForm from './ModelForm/AttackPathForm.svelte';
	import SecurityExceptionForm from './ModelForm/SecurityExceptionForm.svelte';
	import FindingForm from './ModelForm/FindingForm.svelte';
	import FindingsAssessmentForm from './ModelForm/FindingsAssessmentForm.svelte';
	import PostureAssessmentForm from './ModelForm/PostureAssessmentForm.svelte';
	import IncidentForm from './ModelForm/IncidentForm.svelte';
	import TimelineEntryForm from './ModelForm/TimelineEntryForm.svelte';
	import TaskTemplateForm from './ModelForm/TaskTemplateForm.svelte';
	import TaskNodeForm from './ModelForm/TaskNodeForm.svelte';
	import BusinessImpactAnalysisForm from './ModelForm/BusinessImpactAnalysisForm.svelte';
	import AssetAssessmentForm from './ModelForm/AssetAssessmentForm.svelte';
	import EscalationThresholdForm from './ModelForm/EscalationThresholdForm.svelte';
	import CampaignForm from './ModelForm/CampaignForm.svelte';
	import ElementaryActionForm from './ModelForm/ElementaryActionForm.svelte';
	import ThreatModelForm from './ModelForm/ThreatModelForm.svelte';
	import OperatingModeForm from './ModelForm/OperatingModeForm.svelte';
	import KillChainForm from './ModelForm/KillChainForm.svelte';
	import OrganisationIssueForm from './ModelForm/OrganisationIssueForm.svelte';
	import OrganisationObjectiveForm from './ModelForm/OrganisationObjectiveForm.svelte';
	import QuantitativeRiskStudyForm from './ModelForm/QuantitativeRiskStudyForm.svelte';
	import QuantitativeRiskScenarioForm from './ModelForm/QuantitativeRiskScenarioForm.svelte';
	import QuantitativeRiskHypothesisForm from './ModelForm/QuantitativeRiskHypothesisForm.svelte';
	import TerminologyForm from './ModelForm/TerminologyForm.svelte';
	import ObjectClassificationForm from './ModelForm/ObjectClassificationForm.svelte';
	import ClassificationLevelForm from './ModelForm/ClassificationLevelForm.svelte';
	import AssetClassForm from './ModelForm/AssetClassForm.svelte';
	import CustomFieldDefinitionForm from './ModelForm/CustomFieldDefinitionForm.svelte';
	import RoleForm from './ModelForm/RoleForm.svelte';
	import EvidenceRevisionForm from './ModelForm/EvidenceRevisionForm.svelte';
	import GenericCollectionForm from './ModelForm/GenericCollectionForm.svelte';
	import DocumentContainerForm from './ModelForm/DocumentContainerForm.svelte';
	import DocumentTemplateForm from './ModelForm/DocumentTemplateForm.svelte';
	import AccreditationForm from './ModelForm/AccreditationForm.svelte';
	import ProjectForm from './ModelForm/ProjectForm.svelte';
	import ResponsibilityMatrixForm from './ModelForm/ResponsibilityMatrixForm.svelte';
	import WorkflowForm from './ModelForm/WorkflowForm.svelte';
	import ResponsibilityMatrixActivityForm from './ModelForm/ResponsibilityMatrixActivityForm.svelte';
	import ResponsibilityAssignmentForm from './ModelForm/ResponsibilityAssignmentForm.svelte';
	import ResponsibilityRoleForm from './ModelForm/ResponsibilityRoleForm.svelte';
	import MetricDefinitionForm from './ModelForm/MetricDefinitionForm.svelte';
	import MetricInstanceForm from './ModelForm/MetricInstanceForm.svelte';
	import CustomMetricSampleForm from './ModelForm/CustomMetricSampleForm.svelte';
	import DashboardForm from './ModelForm/DashboardForm.svelte';
	import DashboardWidgetForm from './ModelForm/DashboardWidgetForm.svelte';
	import DashboardTextWidgetForm from './ModelForm/DashboardTextWidgetForm.svelte';
	import DashboardBuiltinWidgetForm from './ModelForm/DashboardBuiltinWidgetForm.svelte';

	import AutocompleteSelect from './AutocompleteSelect.svelte';

	import { modelSchema } from '#lib/utils/schemas.js';
	import { getModelInfo } from '#lib/utils/crud.js';
	import type { ModelInfo, urlModel, CacheLock } from '#lib/utils/types.js';
	import { superForm, superValidate, type SuperValidated } from 'sveltekit-superforms';
	import type { FormDataShape } from '#lib/utils/schemas.js';
	import { browser } from '$app/env';
	import { page } from '$app/state';
	import { m } from '#paraglide/messages.js';
	import { zod4 as zod } from 'sveltekit-superforms/adapters';
	import { getSecureRedirect } from '#lib/utils/helpers.js';
	import { createModalCache } from '#lib/utils/stores.js';
	import FilteringLabelForm from './ModelForm/FilteringLabelForm.svelte';
	import OperationalScenarioForm from './ModelForm/OperationalScenarioForm.svelte';
	import StrategicScenarioForm from './ModelForm/StrategicScenarioForm.svelte';
	import { goto } from '#lib/utils/breadcrumbs.js';
	import { safeTranslate } from '#lib/utils/i18n.js';

	interface Props {
		form: SuperValidated<FormDataShape>;
		invalidateAll?: boolean; // set to false to keep form data using muliple forms on a page
		taintedMessage?: string | boolean;
		model: ModelInfo;
		context?: string;
		origin?: string | null;
		caching?: boolean;
		closeModal?: boolean;
		parent?: any;
		suggestions?: { [key: string]: any };
		cancelButton?: boolean;
		duplicate?: boolean;
		importFolder?: boolean;
		customNameDescription?: boolean;
		customFolder?: boolean;
		/** Folder types the domain picker offers; overrides the per-model default. */
		folderContentTypes?: string[];
		onFolderChange?: (folderId: string) => void;
		additionalInitialData?: any;
		schema?: any;
		object?: Record<string, any>;
		[key: string]: any;
	}

	let {
		form,
		invalidateAll = true,
		taintedMessage = m.taintedFormMessage(),
		model,
		context = 'default',
		origin = null,
		caching = false,
		closeModal = false,
		parent = {},
		suggestions = {},
		cancelButton = true,
		duplicate = false,
		importFolder = false,
		customNameDescription = false,
		customFolder = false,
		folderContentTypes = undefined,
		onFolderChange = undefined,
		additionalInitialData = {},
		schema = modelSchema(model.urlModel),
		object = {},
		...rest
	}: Props = $props();

	const URLModel = model.urlModel as urlModel;

	const HIDDEN_FOLDER_MODELS: Set<string> = new Set([
		'feared-events',
		'stakeholders',
		'attack-paths',
		'ro-to',
		'strategic-scenarios',
		'operational-scenarios',
		'operating-modes',
		'kill-chains',
		'evidence-revisions'
	]);

	let selectedFolder = $state<string | undefined>(undefined);
	let folderKey = $state(0);
	let isAutoFillingFolder = $state(false);

	function handleFolderChange(folderId: string) {
		selectedFolder = folderId;
		if (!isAutoFillingFolder && _form.form?.data?.perimeter) {
			_form.form.update((currentData) => ({
				...currentData,
				perimeter: undefined
			}));
		}
		isAutoFillingFolder = false;
		onFolderChange?.(folderId);
	}

	async function handlePerimeterChange(perimeterId: string) {
		if (perimeterId && !selectedFolder) {
			try {
				const response = await fetch(`/perimeters/${perimeterId}`);
				if (response.ok) {
					const perimeter = await response.json();
					if (perimeter.folder?.id) {
						isAutoFillingFolder = true;
						selectedFolder = perimeter.folder.id;
						_form.form.update((currentData) => ({
							...currentData,
							folder: perimeter.folder.id
						}));
						folderKey++;
					}
				}
			} catch (error) {
				console.error('Error fetching perimeter:', error);
			}
		}
	}

	const modelName = model.name ?? getModelInfo(URLModel).name;
	const defaultFolderWritePermission =
		context === 'edit' ? `change_${modelName}` : `add_${modelName}`;
	setContext('folderTreeDefaultWritePermission', defaultFolderWritePermission);
	// Pickers keep links to objects the user cannot see only when this form edits an
	// existing object: on a create, clone or duplicate every id is a new link.
	setContext('formKeepsHiddenLinks', Boolean(object?.id) && context !== 'clone' && !duplicate);

	function cancel(): void {
		if (browser) {
			var currentUrl = window.location.href;
			var url = new URL(currentUrl);
			var nextValue = getSecureRedirect(url.searchParams.get('next'));
			if (nextValue) goto(nextValue);
		}
	}
	let shape = $derived(schema.shape || schema._def?.schema?.shape);
	let updated_fields = new Set();

	function makeCacheLock(): CacheLock {
		let resolve: (_: any) => any = (_) => _;
		const promise = new Promise((res) => {
			resolve = res;
		});
		return { resolve, promise };
	}

	let cacheLocks = $state({});
	run(() => {
		if (shape)
			cacheLocks = Object.keys(shape).reduce((acc, field) => {
				acc[field] = makeCacheLock();
				return acc;
			}, {});
	});

	let formDataCache = $state({});
	let urlModelFromPage = $state();

	run(() => {
		if (page) {
			urlModelFromPage = `${page.url}`.replace(/^.*:\/\/[^/]+/, '');
			createModalCache.setModelName(urlModelFromPage);
			if (caching) {
				const currentCache = createModalCache.data[model.urlModel];
				if (!currentCache) {
					createModalCache.data[model.urlModel] = formDataCache;
				} else {
					formDataCache = currentCache;
				}
			}
		}
	});

	$effect(() => {
		createModalCache.data[model.urlModel] = formDataCache;
	});

	run(() => {
		if (caching) {
			for (const key of Object.keys(cacheLocks)) {
				cacheLocks[key].resolve(formDataCache[key]);
			}
		}
	});

	let missingConstraints: string[] = $state([]);
	// Context function to update missing constraints
	function updateMissingConstraint(field: string, isMissing: boolean) {
		if (isMissing && !missingConstraints.includes(field)) {
			missingConstraints = [...missingConstraints, field];
		} else if (!isMissing) {
			missingConstraints = missingConstraints.filter((f) => f !== field);
		}
	}
	setContext('updateMissingConstraint', updateMissingConstraint);

	onDestroy(() => {
		missingConstraints = [];
		createModalCache.garbageCollect();
	});

	let isLoading = $state(false);
	let dependenciesLoading = $state(false);
	const _form = superForm(form, {
		dataType: shape?.attachment ? 'form' : 'json',
		enctype: shape?.attachment ? 'multipart/form-data' : 'application/x-www-form-urlencoded',
		invalidateAll,
		applyAction: rest.applyAction ?? true,
		resetForm: rest.resetForm ?? false,
		validators: zod(schema),
		taintedMessage,
		validationMethod: 'auto',
		onUpdated: async ({ form }) => {
			isLoading = false;
			if (form.message?.redirect) {
				goto(getSecureRedirect(form.message.redirect));
			}
			if (form.valid && !form.message?.error) {
				if (parent && typeof parent.onConfirm === 'function') {
					parent.onConfirm();
				}
				createModalCache.deleteCache(model.urlModel);
			}
		},
		onError: ({ result }) => {
			// a transport-level failure never fires onUpdated; clear the busy state so
			// the form doesn't stay stuck on "loading" until the modal is closed
			isLoading = false;
			console.error(result.error);
		}
	});

	let previousFormErrors = $derived('');
	const { form: formData, errors } = _form;

	errors.subscribe((newErrors) => {
		const errorCount = Object.values(newErrors).reduce((acc, error) => (acc += error ? 1 : 0), 0);
		const stringifiedErrors = JSON.stringify([Date.now(), newErrors]);

		if (errorCount && stringifiedErrors !== previousFormErrors) {
			isLoading = false;
			previousFormErrors = stringifiedErrors;
		}
	});
</script>

{#if missingConstraints.length > 0}
	<div class="mb-4 p-4 bg-red-100 text-red-700 rounded-lg">
		{m.missingMandatoyObjects1({ model: safeTranslate(model.localName) })}:
		{#each missingConstraints as key}
			<li class="font-bold">{safeTranslate(key)}</li>
		{/each}
		{m.missingMandatoyObjects2()}
	</div>
{/if}
<SuperForm
	class="flex flex-col space-y-3"
	dataType={shape.attachment ? 'form' : 'json'}
	enctype={shape.attachment ? 'multipart/form-data' : 'application/x-www-form-urlencoded'}
	data={form}
	{_form}
	{invalidateAll}
	validators={zod(schema)}
	onUpdated={() => createModalCache.deleteCache(model.urlModel)}
	{...rest}
>
	{#snippet children({ form, data, initialData })}
		<input type="hidden" name="urlmodel" value={model.urlModel} />
		{#if additionalInitialData?.genericcollection}
			<input
				type="hidden"
				name="genericcollection"
				value={additionalInitialData.genericcollection}
			/>
		{/if}
		<!--NOTE: Not the cleanest pattern, will refactor-->
		<!--TODO: Refactor-->
		{#if shape.reference_control && !duplicate}
			<AutocompleteSelect
				{form}
				optionsEndpoint="reference-controls"
				optionsExtraFields={[['folder', 'str']]}
				optionsLabelField="auto"
				optionsInfoFields={{
					fields: [{ field: 'category', translate: true }],
					position: 'prefix'
				}}
				optionsSuggestions={suggestions['reference_control']}
				field="reference_control"
				cacheLock={cacheLocks['reference_control']}
				bind:cachedValue={formDataCache['reference_control']}
				label={m.referenceControl()}
				helpText={m.referenceControlHelpText()}
				nullable={true}
				onChange={async (e) => {
					if (e) {
						await fetch(`/reference-controls/${e}`)
							.then((r) => r.json())
							.then((r) => {
								form.form.update((currentData) => {
									if (
										context === 'edit' &&
										currentData['reference_control'] === initialData['reference_control'] &&
										!updated_fields.has('reference_control')
									) {
										return currentData; // Keep the current values in the edit form.
									}
									updated_fields.add('reference_control');
									// Only auto-fill name if it's empty OR user hasn't manually edited it
									const shouldUpdateName = !currentData.name || !updated_fields.has('name');
									return {
										...currentData,
										name: shouldUpdateName ? r.name : currentData.name,
										category: r.category,
										csf_function: r.csf_function,
										ref_id: r.ref_id ?? currentData.ref_id ?? ''
									};
								});
							});
					}
				}}
			/>
		{/if}
		{#if shape.name && !customNameDescription}
			{#if shape.ref_id}
				<div class="grid grid-cols-[minmax(0,1fr)_minmax(0,2fr)] compact:grid-cols-1 gap-4">
					<TextField
						{form}
						field="ref_id"
						label={m.refId()}
						cacheLock={cacheLocks['ref_id']}
						bind:cachedValue={formDataCache['ref_id']}
					/>
					<TextField
						{form}
						field="name"
						label={m.name()}
						cacheLock={cacheLocks['name']}
						bind:cachedValue={formDataCache['name']}
						data-focusindex="0"
						oninput={() => {
							updated_fields.add('name');
						}}
					/>
				</div>
			{:else}
				<TextField
					{form}
					field="name"
					label={m.name()}
					cacheLock={cacheLocks['name']}
					bind:cachedValue={formDataCache['name']}
					data-focusindex="0"
					oninput={() => {
						updated_fields.add('name');
					}}
				/>
			{/if}
		{/if}
		{#if shape.description && !customNameDescription}
			<MarkdownField
				{form}
				field="description"
				label={m.description()}
				cacheLock={cacheLocks['description']}
				bind:cachedValue={formDataCache['description']}
				data-focusindex="1"
			/>
		{/if}
		{#if shape.folder && !customFolder && !['validation-flows', 'findings', 'entity-assessments', 'quick-form-publications'].includes(URLModel)}
			{#key folderKey}
				<FolderTreeSelect
					{form}
					field="folder"
					cacheLock={cacheLocks['folder']}
					bind:cachedValue={formDataCache['folder']}
					label={m.domain()}
					hidden={HIDDEN_FOLDER_MODELS.has(URLModel) ||
						(['evidences', 'task-templates'].includes(URLModel) && page.data?.user?.is_third_party)}
					disabled={(URLModel === 'entities' && object?.builtin) ||
						(URLModel === 'perimeters' && !!initialData?.folder)}
					contentTypes={folderContentTypes ??
						(['compliance-assessments', 'evidences'].includes(URLModel)
							? ['DO', 'GL', 'EN']
							: undefined)}
					onlyCurrentEnclave={['compliance-assessments', 'task-templates'].includes(URLModel)}
					helpText={URLModel === 'campaigns'
						? m.campaignDomainHelpText()
						: URLModel === 'custom-fields'
							? m.customFieldFolderHelpText()
							: undefined}
					onChange={handleFolderChange}
					mount={handleFolderChange}
				/>
			{/key}
			{#if shape.perimeter && !HIDDEN_FOLDER_MODELS.has(URLModel)}
				{#key selectedFolder}
					<AutocompleteSelect
						{form}
						optionsEndpoint="perimeters"
						optionsDetailedUrlParameters={selectedFolder ? [['folder', selectedFolder]] : []}
						optionsExtraFields={[['folder', 'str']]}
						field="perimeter"
						nullable
						cacheLock={cacheLocks['perimeter']}
						bind:cachedValue={formDataCache['perimeter']}
						label={m.perimeter()}
						onChange={handlePerimeterChange}
					/>
				{/key}
			{/if}
		{/if}
		{#if URLModel === 'perimeters'}
			<PerimeterForm {form} {model} {cacheLocks} {formDataCache} {initialData} />
		{:else if URLModel === 'folders' || URLModel === 'folders-import'}
			<FolderForm
				{form}
				{importFolder}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{...rest}
			/>
		{:else if URLModel === 'idp-groups'}
			<IdpGroupForm {form} {model} {cacheLocks} {formDataCache} {shape} {context} />
		{:else if URLModel === 'service-accounts'}
			<ServiceAccountForm {form} {model} {cacheLocks} {formDataCache} {shape} {context} {object} />
		{:else if URLModel === 'identity-providers'}
			<IdentityProviderForm {form} {model} {cacheLocks} {formDataCache} {shape} />
		{:else if URLModel === 'risk-assessments'}
			<RiskAssessmentForm
				{form}
				{model}
				{duplicate}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{context}
				{updated_fields}
				{...rest}
			/>
		{:else if URLModel === 'document-containers'}
			<DocumentContainerForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{context}
			/>
		{:else if URLModel === 'document-templates'}
			<DocumentTemplateForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{context}
			/>
		{:else if URLModel === 'threats'}
			<ThreatForm {form} {model} {cacheLocks} {formDataCache} {initialData} {...rest} />
		{:else if URLModel === 'security-advisories'}
			<SecurityAdvisoryForm {form} {model} {cacheLocks} {formDataCache} {initialData} {...rest} />
		{:else if URLModel === 'cwes'}
			<CWEForm {form} {model} {cacheLocks} {formDataCache} {initialData} {...rest} />
		{:else if URLModel === 'risk-scenarios'}
			<RiskScenarioForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{context}
				{...rest}
			/>
		{:else if URLModel === 'applied-controls' || URLModel === 'policies'}
			<AppliedControlsPoliciesForm
				{form}
				{model}
				{duplicate}
				{cacheLocks}
				{formDataCache}
				{schema}
				{origin}
				{initialData}
				{context}
				{object}
				{...rest}
			/>
		{:else if URLModel === 'vulnerabilities'}
			<VulnerabilitiesForm {form} {model} {cacheLocks} {formDataCache} {initialData} {...rest} />
		{:else if URLModel === 'risk-acceptances'}
			<RiskAcceptancesForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{object}
				{initialData}
				$page={page}
				{...rest}
			/>
		{:else if URLModel === 'validation-flows'}
			<ValidationFlowForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{object}
				{initialData}
				{...rest}
			/>
		{:else if URLModel === 'reference-controls'}
			<ReferenceControlsForm {form} {model} {cacheLocks} {formDataCache} {initialData} {...rest} />
		{:else if URLModel === 'evidences'}
			<EvidencesForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{context}
				{...rest}
			/>
		{:else if URLModel === 'compliance-assessments'}
			<ComplianceAssessmentsForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{context}
				bind:loading={dependenciesLoading}
				{...rest}
			/>
		{:else if URLModel === 'campaigns'}
			<CampaignForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				initialData={{ ...initialData, ...additionalInitialData }}
				{object}
				{context}
				{...rest}
			/>
		{:else if URLModel === 'assets'}
			<AssetsForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{data}
				{...rest}
			/>
		{:else if URLModel === 'requirement-assessments'}
			<RequirementAssessmentsForm {form} {model} {cacheLocks} {formDataCache} {context} {...rest} />
		{:else if URLModel === 'entities'}
			<EntitiesForm {form} {model} {cacheLocks} {formDataCache} {initialData} {object} {...rest} />
		{:else if URLModel === 'entity-assessments'}
			<EntityAssessmentForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{context}
				{...rest}
			/>
		{:else if URLModel === 'solutions'}
			<SolutionsForm {form} {model} {cacheLocks} {formDataCache} {initialData} {object} {...rest} />
		{:else if URLModel === 'contracts'}
			<ContractsForm {form} {model} {cacheLocks} {formDataCache} {initialData} {...rest} />
		{:else if URLModel === 'entity-scores'}
			<EntityScoreForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{...rest}
			/>
		{:else if URLModel === 'tiers'}
			<TierForm {form} {model} {cacheLocks} {formDataCache} {initialData} {object} />
		{:else if URLModel === 'representatives'}
			<RepresentativesForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{object}
				{context}
				{...rest}
			/>
		{:else if URLModel === 'frameworks'}
			<FrameworksForm {form} {model} {cacheLocks} {formDataCache} {...rest} />
		{:else if URLModel === 'users'}
			<UsersForm {form} {model} {cacheLocks} {formDataCache} {shape} {context} {...rest} />
		{:else if URLModel === 'teams'}
			<TeamForm {form} {model} {cacheLocks} {formDataCache} {shape} {context} {...rest} />
		{:else if URLModel === 'sso-settings'}
			<SsoSettingsForm {form} {model} {cacheLocks} {formDataCache} {data} {...rest} />
		{:else if URLModel === 'general-settings'}
			<GeneralSettingsForm {form} {model} {cacheLocks} {formDataCache} {data} {...rest} />
		{:else if URLModel === 'feature-flags'}
			<FeatureFlagsSettingForm {form} {model} {cacheLocks} {formDataCache} {data} {...rest} />
		{:else if URLModel === 'vulnerability-sla'}
			<VulnerabilitySlaSettingForm {form} {model} />
		{:else if URLModel === 'sec-intel-feeds'}
			<SecIntelFeedsSettingForm {form} {model} />
		{:else if URLModel === 'filtering-labels'}
			<FilteringLabelForm {form} {model} {cacheLocks} {formDataCache} {...rest} />
		{:else if URLModel === 'business-impact-analysis'}
			<BusinessImpactAnalysisForm
				{form}
				{model}
				{duplicate}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{context}
				{updated_fields}
				{...rest}
			/>
		{:else if URLModel === 'asset-assessments'}
			<AssetAssessmentForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{context}
				{initialData}
				{...rest}
			/>
		{:else if URLModel === 'escalation-thresholds'}
			<EscalationThresholdForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{context}
				{initialData}
				{...rest}
			/>
		{:else if URLModel === 'processings'}
			<ProcessingForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				initialData={{ ...initialData, ...additionalInitialData }}
				{context}
				{...rest}
			/>
		{:else if URLModel === 'purposes'}
			<PurposeForm {form} {model} {cacheLocks} {formDataCache} {context} {initialData} {...rest} />
		{:else if URLModel === 'personal-data'}
			<PersonalDataForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{context}
				{initialData}
				{...rest}
			/>
		{:else if URLModel === 'data-subjects'}
			<DataSubjectForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{context}
				{initialData}
				{...rest}
			/>
		{:else if URLModel === 'data-recipients'}
			<DataRecipientForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{context}
				{initialData}
				{...rest}
			/>
		{:else if URLModel === 'data-contractors'}
			<DataContractorForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{context}
				{initialData}
				{...rest}
			/>
		{:else if URLModel === 'data-transfers'}
			<DataTransferForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{context}
				{initialData}
				{...rest}
			/>
		{:else if URLModel === 'right-requests'}
			<RightRequestForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{context}
				{initialData}
				{...rest}
			/>
		{:else if URLModel === 'data-breaches'}
			<DataBreachForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{context}
				{initialData}
				{...rest}
			/>
		{:else if URLModel === 'ebios-rm'}
			<EbiosRmForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{context}
				{object}
				{duplicate}
				{...rest}
			/>
		{:else if URLModel === 'feared-events'}
			<FearedEventForm {form} {model} {cacheLocks} {formDataCache} {initialData} {...rest} />
		{:else if URLModel === 'ro-to'}
			<RoToForm {form} {model} {cacheLocks} {formDataCache} {initialData} {context} {...rest} />
		{:else if URLModel === 'stakeholders'}
			<StakeholderForm {form} {model} {cacheLocks} {formDataCache} {context} {...rest} />
		{:else if URLModel === 'strategic-scenarios'}
			<StrategicScenarioForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{context}
				{...rest}
			/>
		{:else if URLModel === 'attack-paths'}
			<AttackPathForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{additionalInitialData}
				{...rest}
			/>
		{:else if URLModel === 'operational-scenarios'}
			<OperationalScenarioForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{context}
				{object}
				{...rest}
			/>
		{:else if URLModel === 'quick-form-publications'}
			<QuickFormPublicationForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{context}
				{...rest}
			/>
		{:else if URLModel === 'quick-form-responses'}
			<QuickFormResponseForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{context}
				{object}
				{...rest}
			/>
		{:else if URLModel === 'security-exceptions'}
			<SecurityExceptionForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{context}
				{...rest}
			/>
		{:else if URLModel === 'findings'}
			<FindingForm {form} {model} {cacheLocks} {formDataCache} {initialData} {context} {...rest} />
		{:else if URLModel === 'findings-assessments'}
			<FindingsAssessmentForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{context}
				{...rest}
			/>
		{:else if URLModel === 'posture-assessments'}
			<PostureAssessmentForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{...rest}
			/>
		{:else if URLModel === 'incidents'}
			<IncidentForm {form} {model} {cacheLocks} {formDataCache} {initialData} {context} {...rest} />
		{:else if URLModel === 'timeline-entries'}
			<TimelineEntryForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				initialData={model.initialData}
				{context}
				{...rest}
			/>
		{:else if URLModel === 'task-templates'}
			<TaskTemplateForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{context}
				{object}
				{...rest}
			/>
		{:else if URLModel === 'task-nodes'}
			<TaskNodeForm {form} {model} {cacheLocks} {formDataCache} {context} {...rest} />
		{:else if URLModel === 'threat-models'}
			<ThreatModelForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{...rest}
			/>
		{:else if URLModel === 'elementary-actions'}
			<ElementaryActionForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{context}
				{...rest}
			/>
		{:else if URLModel === 'operating-modes'}
			<OperatingModeForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				initialData={model.initialData}
				{context}
				{object}
				{...rest}
			/>
		{:else if URLModel === 'kill-chains'}
			<KillChainForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				initialData={model.initialData}
				{object}
				{context}
				{...rest}
			/>
		{:else if URLModel === 'quantitative-risk-studies'}
			<QuantitativeRiskStudyForm
				{form}
				{model}
				{duplicate}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{context}
			/>
		{:else if URLModel === 'quantitative-risk-scenarios'}
			<QuantitativeRiskScenarioForm
				{form}
				{model}
				{duplicate}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{context}
			/>
		{:else if URLModel === 'quantitative-risk-hypotheses'}
			<QuantitativeRiskHypothesisForm
				{form}
				{model}
				{duplicate}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{context}
			/>
		{:else if URLModel === 'organisation-issues'}
			<OrganisationIssueForm {form} {model} {cacheLocks} {formDataCache} {initialData} />
		{:else if URLModel === 'organisation-objectives'}
			<OrganisationObjectiveForm {form} {model} {cacheLocks} {formDataCache} {initialData} />
		{:else if URLModel === 'terminologies'}
			<TerminologyForm {form} {model} {cacheLocks} {formDataCache} {initialData} {object} />
		{:else if URLModel === 'object-classifications'}
			<ObjectClassificationForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
			/>
		{:else if URLModel === 'classification-levels'}
			<ClassificationLevelForm {form} {model} {cacheLocks} {formDataCache} {initialData} {object} />
		{:else if URLModel === 'asset-class'}
			<AssetClassForm {form} {model} {cacheLocks} {formDataCache} {initialData} {object} />
		{:else if URLModel === 'custom-fields'}
			<CustomFieldDefinitionForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{context}
			/>
		{:else if URLModel === 'roles'}
			<RoleForm {form} {model} {cacheLocks} {formDataCache} {context} />
		{:else if URLModel === 'evidence-revisions'}
			<EvidenceRevisionForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{context}
			/>
		{:else if URLModel === 'generic-collections'}
			<GenericCollectionForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{context}
			/>
		{:else if URLModel === 'accreditations'}
			<AccreditationForm {form} {model} {cacheLocks} {formDataCache} {initialData} {object} />
		{:else if URLModel === 'projects'}
			<ProjectForm {form} {model} {cacheLocks} {formDataCache} {initialData} {object} />
		{:else if URLModel === 'responsibility-matrices'}
			<ResponsibilityMatrixForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{context}
			/>
		{:else if URLModel === 'workflows'}
			<WorkflowForm {form} {model} {cacheLocks} {formDataCache} {initialData} {object} {context} />
		{:else if URLModel === 'responsibility-matrix-activities'}
			<ResponsibilityMatrixActivityForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{context}
			/>
		{:else if URLModel === 'responsibility-assignments'}
			<ResponsibilityAssignmentForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{object}
				{context}
			/>
		{:else if URLModel === 'responsibility-roles'}
			<ResponsibilityRoleForm {form} {model} {cacheLocks} {formDataCache} {initialData} {object} />
		{:else if URLModel === 'metric-definitions'}
			<MetricDefinitionForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				{initialData}
				{data}
				{object}
				{...rest}
			/>
		{:else if URLModel === 'metric-instances'}
			<MetricInstanceForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				initialData={{ ...initialData, ...additionalInitialData }}
				{data}
				{object}
				{...rest}
			/>
		{:else if URLModel === 'custom-metric-samples'}
			<CustomMetricSampleForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				initialData={{ ...initialData, ...additionalInitialData }}
				{data}
				{object}
				{...rest}
			/>
		{:else if URLModel === 'dashboards'}
			<DashboardForm
				{form}
				{cacheLocks}
				{formDataCache}
				initialData={{ ...initialData, ...additionalInitialData }}
				{...rest}
			/>
		{:else if URLModel === 'dashboard-widgets'}
			<DashboardWidgetForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				initialData={{ ...initialData, ...additionalInitialData }}
				{object}
				{...rest}
			/>
		{:else if URLModel === 'dashboard-text-widgets'}
			<DashboardTextWidgetForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				initialData={{ ...initialData, ...additionalInitialData }}
				{data}
				{object}
			/>
		{:else if URLModel === 'dashboard-builtin-widgets'}
			<DashboardBuiltinWidgetForm
				{form}
				{model}
				{cacheLocks}
				{formDataCache}
				initialData={{ ...initialData, ...additionalInitialData }}
				{object}
				{...rest}
			/>
		{/if}
		<div
			class="flex flex-row justify-between space-x-4 sticky bottom-0 backdrop-blur-sm pt-4 pb-2 border-t border-surface-200-800"
		>
			{#if closeModal}
				<button
					class="btn bg-surface-400-600 text-white font-semibold w-full"
					data-testid="cancel-button"
					type="button"
					onclick={(event) => {
						parent.onClose(event);
						createModalCache.deleteCache(model.urlModel);
					}}>{m.cancel()}</button
				>
				<button
					class="btn preset-filled-primary-500 font-semibold w-full {isLoading
						? 'cursor-wait'
						: ''}"
					data-testid="save-button"
					type="submit"
					disabled={dependenciesLoading}
					onclick={(e) => {
						// a full-graph duplicate is a long request: show a busy state and block re-clicks
						if (duplicate) {
							if (isLoading) {
								e.preventDefault();
								e.stopPropagation();
								return;
							}
							// only enter the busy state once the form is valid; otherwise the browser
							// blocks the submit (e.g. empty required name), superForm never runs and
							// isLoading would stay stuck on "loading" until the modal is closed.
							// Validate against `schema` (the duplicate schema), not the full study
							// schema modelSchema(URLModel) returns, which requires risk_matrix.
							if (!schema.safeParse($formData).success) return;
							isLoading = true;
							return;
						}
						if (URLModel !== 'folders-import') return;
						if (isLoading) {
							e.preventDefault();
							e.stopPropagation();
							return;
						}

						const importSchema = modelSchema(URLModel);
						const result = importSchema.safeParse($formData);
						if (!result.success) return;

						isLoading = true;
					}}
				>
					{#if isLoading}
						{m.loading()} <LoadingSpinner />
					{:else}
						{m.save()}
					{/if}
				</button>
			{:else}
				{#if cancelButton}
					<button
						class="btn bg-surface-400-600 text-white font-semibold w-full"
						data-testid="cancel-button"
						type="button"
						onclick={cancel}>{m.cancel()}</button
					>
				{/if}
				<button
					class="btn preset-filled-primary-500 font-semibold w-full"
					data-testid="save-button"
					type="submit"
					disabled={dependenciesLoading}>{m.save()}</button
				>
			{/if}
		</div>
	{/snippet}
</SuperForm>
