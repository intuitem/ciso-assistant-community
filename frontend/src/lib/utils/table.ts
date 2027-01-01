import { m } from '#paraglide/messages.js';
import AutocompleteSelect from '#lib/components/Forms/AutocompleteSelect.svelte';
import DateFilter from '#lib/components/Forms/DateFilter.svelte';
import type { ComponentType } from 'svelte';
import type { Option } from 'svelte-multiselect';
import type { urlModel } from './types';

import ChangeStatus from '#lib/components/ContextMenu/applied-controls/ChangeStatus.svelte';
import ChangeImpact from '#lib/components/ContextMenu/applied-controls/ChangeImpact.svelte';
import ChangeEffort from '#lib/components/ContextMenu/applied-controls/ChangeEffort.svelte';
import ChangeCsfFunction from '#lib/components/ContextMenu/applied-controls/ChangeCsfFunction.svelte';
import EvidenceChangeStatus from '#lib/components/ContextMenu/evidences/ChangeStatus.svelte';
import WorkflowToggleActive from '#lib/components/ContextMenu/workflows/ToggleActive.svelte';
import TaskNodeChangeStatus from '#lib/components/ContextMenu/task-nodes/ChangeStatus.svelte';
import { getModelInfo, isFieldFlagEnabled } from './crud';
import { folderBatchActions } from '#lib/utils/folder-batch-actions.js';
import { toCamelCase } from './locales';
import SelectObject from '#lib/components/ContextMenu/ebios-rm/SelectObject.svelte';
import ChangePriority from '#lib/components/ContextMenu/applied-controls/ChangePriority.svelte';
import ReplaceWith from '#lib/components/ContextMenu/applied-controls/ReplaceWith.svelte';
import ChangeAttackStage from '#lib/components/ContextMenu/elementary-actions/ChangeAttackStage.svelte';
import VulnerabilityChangeStatus from '#lib/components/ContextMenu/vulnerabilities/ChangeStatus.svelte';
import VulnerabilityChangeSeverity from '#lib/components/ContextMenu/vulnerabilities/ChangeSeverity.svelte';
import AssessTier from '#lib/components/ContextMenu/AssessTier.svelte';
import ChangeTier from '#lib/components/ContextMenu/ChangeTier.svelte';
import ProcessingScreenDpia from '#lib/components/ContextMenu/processings/ScreenDpia.svelte';
import ProcessingChangeDpiaRequired from '#lib/components/ContextMenu/processings/ChangeDpiaRequired.svelte';
import ChangeChoiceField from '#lib/components/ContextMenu/ChangeChoiceField.svelte';
import ToggleBooleanField from '#lib/components/ContextMenu/ToggleBooleanField.svelte';
import FolderToggleIamGroups from '#lib/components/ContextMenu/folders/ToggleIamGroups.svelte';
import ToggleRecoveryFlags from '#lib/components/ContextMenu/asset-assessments/ToggleRecoveryFlags.svelte';
import MetricInstanceEditValue from '#lib/components/ContextMenu/metric-instances/EditValue.svelte';

export function tableSourceMapper(source: any[], keys: string[]): any[] {
	return source.map((row) => {
		const mappedRow: any = {};
		keys.forEach((key) => (mappedRow[key] = row[key]));
		return mappedRow;
	});
}

export interface ListViewFilterConfig {
	component: ComponentType;
	// Query params this filter may emit. Defaults to its own key.
	params?: string[];
	props?: {
		label: string;
		optionsEndpoint?: string;
		multiple?: boolean;
		options?: Option[];
		enableDoubleDash?: boolean;
		[key: string]: unknown;
	};
	hide?: boolean;
}

interface ListViewFieldsConfig {
	[key: string]: {
		head: string[];
		body: string[];
		// Extra columns offered via the column selector but hidden by default; `head`/`body` stay the defaults.
		optionalFields?: { head: string[]; body: string[] };
		meta?: string[];
		breadcrumb_link_disabled?: boolean;
		// Offered on every model since most have a description; set false for one that
		// does not, or the column picker offers a column that can only be blank.
		hasDescription?: boolean;
		// Give rows matching a condition more visual weight. Purely presentational.
		// `equals` defaults to true, `class` to a semibold weight.
		rowEmphasis?: { field: string; equals?: unknown; class?: string };
		// Send a row click somewhere other than this model's own detail page.
		// `modelField` holds the target's Django model name, `idField` its id, and the
		// optional `markField` is a boolean PATCHed to true on open.
		rowNavigation?: {
			modelField: string;
			idField: string;
			markField?: string;
			/** Row `type` -> page to open when the target has no detail page. */
			pathByType?: Record<string, string>;
		};
		// Filters the list can be grouped by; keep in sync with the viewset's `group_by_fields`.
		groupBy?: string[];
		filters?: {
			[key: string]: ListViewFilterConfig | undefined;
		};
	};
}

const YES_NO_OPTIONS = [
	{ label: 'yes', value: 'true' },
	{ label: 'no', value: 'false' }
];

const TRIGGER_TYPE_OPTIONS = [
	{ label: 'triggerManual', value: 'manual' },
	{ label: 'triggerWebhook', value: 'webhook' },
	{ label: 'triggerSchedule', value: 'schedule' },
	{ label: 'triggerInternalEvent', value: 'internal_event' }
];

// Labels are the tokens the API serialises for `content_type`, so the column and this
// filter resolve through the same messages.
const CONTENT_TYPE_OPTIONS = [
	{ label: 'DOMAIN', value: 'DO' },
	{ label: 'GLOBAL', value: 'GL' },
	{ label: 'ENCLAVE', value: 'EN' }
];

const RISK_STAGE_OPTIONS = [
	{ label: 'Inherent', value: 'inherent' },
	{ label: 'Current', value: 'current' },
	{ label: 'Residual', value: 'residual' }
];
const CUSTOM_FIELD_BOOLEAN_OPTIONS = [
	{ label: 'yes', value: 'true' },
	{ label: 'no', value: 'false' }
];

/**
 * Build ModelTable filter configs for enumerable custom fields (choice / multi_choice / boolean).
 * The filter key carries the backend lookup: `cf__<key>__in` (any-of) for choices, `cf__<key>` for
 * booleans — both handled by the backend CustomFieldFilterBackend. The dotless `cf__` prefix keeps
 * the key a flat field name (superforms treats "." as a nested path). Text/number/date fields
 * filter via the API but have no dropdown UI here.
 */
export function buildCustomFieldFilters(
	defs: import('./customFields').CustomFieldDef[]
): Record<string, ListViewFilterConfig> {
	const filters: Record<string, ListViewFilterConfig> = {};
	for (const def of defs ?? []) {
		if (def.filterable === false) continue;
		if (def.field_type === 'choice' || def.field_type === 'multi_choice') {
			filters[`cf__${def.key}__in`] = {
				component: AutocompleteSelect,
				props: {
					label: def.label_localized,
					multiple: true,
					translateOptions: false,
					options: def.choices.map((c) => ({ label: c.label_localized, value: c.value }))
				}
			};
		} else if (def.field_type === 'boolean') {
			filters[`cf__${def.key}`] = {
				component: AutocompleteSelect,
				props: { label: def.label_localized, options: CUSTOM_FIELD_BOOLEAN_OPTIONS }
			};
		}
	}
	return filters;
}

/**
 * Range filter for a date column. `isDateTime` switches the lookups to the `__date` transform,
 * without which an upper bound on a timestamp column excludes the whole of its last day.
 * GenericFilterSet widens any date listed in the viewset's filterset_fields to these lookups,
 * so the backend side is just listing the field name.
 */
export function dateFilter(
	field: string,
	{ isDateTime = false, label = toCamelCase(field) }: { isDateTime?: boolean; label?: string } = {}
): ListViewFilterConfig {
	const base = isDateTime ? `${field}__date` : field;
	return {
		component: DateFilter,
		params: [`${base}__gte`, `${base}__lte`, `${base}__gt`, `${base}__lt`, `${field}__isnull`],
		props: { label, param: field, isDateTime }
	};
}

// Every model carries these, and GenericFilterSet exposes them on every viewset.
export const CREATED_AT_FILTER = dateFilter('created_at', { isDateTime: true });
export const UPDATED_AT_FILTER = dateFilter('updated_at', { isDateTime: true });

export const PERIMETER_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'perimeters/lc_status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'status',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const ACCREDITATION_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'terminologies?field_path=accreditation.status',
		optionsLabelField: 'name',
		label: 'status',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const ACCREDITATION_CATEGORY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'terminologies?field_path=accreditation.category',
		optionsLabelField: 'name',
		label: 'category',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const PROJECT_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'terminologies?field_path=project.status',
		optionsLabelField: 'name',
		label: 'status',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const ASSET_LIFECYCLE_STAGE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'terminologies?field_path=asset.lifecycle_stage',
		optionsLabelField: 'translated_name',
		label: 'lifecycleStage',
		browserCache: 'force-cache',
		multiple: true
	}
};

const ASSET_SECURITY_TIER_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'terminologies?field_path=asset.security_tier',
		optionsLabelField: 'translated_name',
		label: 'securityTier',
		browserCache: 'force-cache',
		multiple: true
	}
};

// Set by the server for the current reader, on open projects only.
export const PROJECT_SECURITY_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'securityStatus',
		translateOptions: false,
		// Labelled on purpose: the raw values translate as generic words, such as "Open".
		options: [
			{
				get label() {
					return m.projectActNow();
				},
				value: 'act_now'
			},
			{
				get label() {
					return m.projectToDecide();
				},
				value: 'to_decide'
			},
			{
				get label() {
					return m.atRisk();
				},
				value: 'at_risk'
			},
			{
				get label() {
					return m.projectOnTrack();
				},
				value: 'on_track'
			},
			{
				get label() {
					return m.openProjects();
				},
				value: 'open'
			},
			{
				get label() {
					return m.projectsNotQualified();
				},
				value: 'not_qualified'
			},
			{
				get label() {
					return m.securityStepsNotStarted();
				},
				value: 'not_started'
			},
			{
				get label() {
					return m.securityStepsInProgress();
				},
				value: 'in_progress'
			},
			{
				get label() {
					return m.approvalPending();
				},
				value: 'waiting'
			},
			{
				get label() {
					return m.allStepsDone();
				},
				value: 'done'
			},
			{
				get label() {
					return m.liveWithoutSignOff();
				},
				value: 'live_without_sign_off'
			},
			{
				get label() {
					return m.tierNotVisible();
				},
				value: 'tier_not_visible'
			}
		],
		multiple: true
	}
};

export const PROJECT_KIND_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'projects/kind',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'kind',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const PROJECT_HEALTH_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'terminologies?field_path=project.health',
		optionsLabelField: 'name',
		label: 'health',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const COMMITMENT_STATE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'commitmentState',
		optionsEndpoint: 'applied-controls/commitment_state',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		multiple: true
	}
};

// Pickers hide deactivated users; filters must not, since filtering on a
// departed owner is how their leftover items get found and reassigned.
const ACTOR_FILTER_ENDPOINT = 'actors?include_inactive=true';

export const ACTOR_TYPE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'type',
		options: [
			{ label: 'user', value: 'user' },
			{ label: 'team', value: 'team' },
			{ label: 'entity', value: 'entity' }
		],
		multiple: true
	}
};

export const COMMITMENT_OWNER_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		label: 'committedBy',
		optionsEndpoint: ACTOR_FILTER_ENDPOINT,
		optionsLabelField: 'str',
		optionsValueField: 'id',
		multiple: true
	}
};

export const DOMAIN_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		optionsEndpoint: 'folders?content_type=DO&content_type=GL',
		label: 'domain',
		multiple: true
	}
};

export const DOCUMENT_TYPE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'document-containers/document_type',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'documentType',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const DOCUMENT_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'document-containers/status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'status',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const DOCUMENT_SOURCE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'document-containers/source',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'source',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const LABELS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		optionsEndpoint: 'filtering-labels',
		label: 'filtering_labels',
		optionsLabelField: 'label',
		multiple: true
	}
};

export const LABEL_USAGE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		options: [
			{ label: 'unused', value: 'unused' },
			{ label: 'usedOnceOrTwice', value: 'rare' },
			{ label: 'lookAlikes', value: 'lookalike' }
		],
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'usage',
		browserCache: 'force-cache',
		multiple: false
	}
};

export const CLASSIFICATION_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'classification-levels',
		optionsLabelField: 'label',
		label: 'classification',
		multiple: true
	}
};

export const LIBRARY_LABELS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'library-filtering-labels',
		label: 'libraryFilteringLabels',
		optionsLabelField: 'label',
		translateOptions: false,
		multiple: true
	}
};

export const CONTENT_TYPE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'contentType',
		options: CONTENT_TYPE_OPTIONS,
		multiple: true
	}
};

export const PRIORITY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'applied-controls/priority',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		browserCache: 'force-cache',
		label: 'priority',
		enableDoubleDash: true,
		multiple: true
	}
};

export const EFFORT_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'applied-controls/effort',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		browserCache: 'force-cache',
		label: 'effort',
		enableDoubleDash: true,
		multiple: true
	}
};

export const PERIMETER_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		label: 'perimeter',
		optionsEndpoint: 'perimeters',
		multiple: true
	}
};

export const RISK_ASSESSMENT_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		options: [
			{ label: 'planned', value: 'planned' },
			{ label: 'in_progress', value: 'in_progress' },
			{ label: 'in_review', value: 'in_review' },
			{ label: 'done', value: 'done' },
			{ label: 'deprecated', value: 'deprecated' }
		],
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'status',
		browserCache: 'force-cache',
		multiple: true,
		enableDoubleDash: true
	}
};

export const QUANT_RISK_SCENARIO_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		options: [
			{ label: 'draft', value: 'draft' },
			{ label: 'open', value: 'open' },
			{ label: 'mitigate', value: 'mitigate' },
			{ label: 'accept', value: 'accept' },
			{ label: 'transfer', value: 'transfer' }
		],
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'status',
		browserCache: 'force-cache',
		multiple: true,
		enableDoubleDash: true
	}
};
export const RISK_STAGE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'risk_stage',
		options: RISK_STAGE_OPTIONS,
		multiple: true
	}
};

export const COMPLIANCE_ASSESSMENT_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'compliance-assessments/status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'status',
		browserCache: 'force-cache',
		multiple: true
	}
};
export const POSTURE_ASSESSMENT_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'posture-assessments/status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'status',
		browserCache: 'force-cache',
		multiple: true
	}
};
export const ENTITY_ASSESSMENT_CONCLUSION_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'entity-assessments/conclusion',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'conclusion',
		browserCache: 'force-cache',
		multiple: true
	}
};
export const ENTITY_ASSESSMENT_ASSIGNMENT_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'entity-assessments/assignment_status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'assignmentStatus',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const REQUIREMENT_ASSESSMENT_RESULT_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'requirement-assessments/result',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'result',
		browserCache: 'force-cache',
		multiple: true
	}
};
export const APPLIED_CONTROL_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'applied-controls/status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'status',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const APPLIED_CONTROL_IMPACT_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'applied-controls/control_impact',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'controlImpact',
		browserCache: 'force-cache',
		enableDoubleDash: true,
		multiple: true
	}
};

export const APPLIED_CONTROL_EFFORT_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'applied-controls/effort',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'effort',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const FINDINGS_BINDER_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'findingsAssessment',
		optionsEndpoint: 'findings-assessments',
		optionsValueField: 'id',
		multiple: true,
		enableDoubleDash: true
	}
};

export const RISK_TOLERANCE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'withinTolerance',
		options: [
			{ label: 'YES', value: 'YES' },
			{ label: 'NO', value: 'NO' }
		],
		multiple: false,
		enableDoubleDash: true
	}
};

export const TOP_RISK_LEVEL_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'briefingHighRisks',
		options: [
			{ label: 'currentRisk', value: 'current' },
			{ label: 'residualRisk', value: 'residual' }
		],
		multiple: false
	}
};

export const TASK_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'task-nodes/status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'status',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const INCIDENT_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'incidents/status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'status',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const CAMPAIGN_KIND_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'campaigns/kind',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'kind',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const CAMPAIGN_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'campaigns/status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'status',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const INCIDENT_DETECTION_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'incidents/detection',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'detection',
		browserCache: 'force-cache',
		multiple: true
	}
};
export const INCIDENT_SEVERITY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'incidents/severity',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'severity',
		browserCache: 'force-cache',
		multiple: true
	}
};
export const FINDINGS_SEVERITY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'findings/severity',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'severity',
		browserCache: 'force-cache',
		multiple: true
	}
};
export const FINDINGS_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'findings/status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'status',
		browserCache: 'force-cache',
		multiple: true
	}
};
export const FINDINGS_PRIORITY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'findings/priority',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'priority',
		browserCache: 'force-cache',
		multiple: true
	}
};
export const EXCEPTION_SEVERITY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'security-exceptions/severity',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'severity',
		browserCache: 'force-cache',
		multiple: true
	}
};
export const EXCEPTION_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'security-exceptions/status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'status',
		browserCache: 'force-cache',
		multiple: true
	}
};
export const PROCESSING_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'processings/status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'status',
		browserCache: 'force-cache',
		multiple: true
	}
};
export const DPIA_REQUIRED_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'processings/dpia_required',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'dpiaRequired',
		browserCache: 'force-cache',
		multiple: false
	}
};
export const DPIA_REQUIREMENT_SOURCE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		// Labelled on purpose: the raw values translate as generic words
		// ("assessment" reads "Audit" in French). Getters follow the current language.
		options: [
			{
				get label() {
					return m.dpiaSourceAssessment();
				},
				value: 'assessment'
			},
			{
				get label() {
					return m.dpiaSourceOverride();
				},
				value: 'override'
			},
			{
				get label() {
					return m.dpiaSourceManual();
				},
				value: 'manual'
			}
		],
		translateOptions: false,
		label: 'source',
		multiple: true
	}
};
export const LEGAL_BASIS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'purposes/legal_basis',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'legalBasis',
		browserCache: 'force-cache',
		multiple: true
	}
};
export const PROCESSING_NATURE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'terminologies?field_path=processing.nature&is_visible=true',
		optionsLabelField: 'translated_name',
		label: 'nature',
		browserCache: 'force-cache',
		multiple: true
	}
};
export const ORGANISATION_OBJECTIVE_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'organisation-objectives/status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'status',
		browserCache: 'force-cache',
		multiple: true
	}
};
export const ORGANISATION_OBJECTIVE_HEALTH_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'organisation-objectives/health',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'health',
		browserCache: 'force-cache',
		multiple: true
	}
};
export const ORGANISATION_ISSUE_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'organisation-issues/status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'status',
		browserCache: 'force-cache',
		multiple: true
	}
};
export const ORGANISATION_ISSUE_CATEGORY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'organisation-issues/category',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'category',
		browserCache: 'force-cache',
		multiple: true
	}
};
export const ORGANISATION_ISSUE_ORIGIN_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'organisation-issues/origin',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'origin',
		browserCache: 'force-cache',
		multiple: true
	}
};
export const TREATMENT_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'risk-scenarios/treatment',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'treatment',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const STATE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'risk-acceptances/state',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'state',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const APPROVER_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		label: 'approver',
		optionsEndpoint: 'users?is_approver=true',
		optionsLabelField: 'email',
		multiple: true
	}
};

export const REQUESTER_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		label: 'requester',
		optionsEndpoint: 'users',
		optionsLabelField: 'email',
		multiple: true
	}
};

export const LINKED_MODELS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'linkedModels',
		optionsEndpoint: 'validation-flows/linked_models',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const APPLIED_CONTROL_LINKED_MODELS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'linkedModels',
		optionsEndpoint: 'applied-controls/linked_models',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const RISK_ASSESSMENT_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		label: 'riskAssessment',
		optionsEndpoint: 'risk-assessments',
		multiple: true
	}
};

// Controls linked to a scenario as an existing or an additional measure.
export const LINKED_RISK_SCENARIO_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		label: 'riskScenario',
		optionsEndpoint: 'risk-scenarios',
		optionsLabelField: 'auto',
		optionsExtraFields: [['risk_assessment', 'str']],
		multiple: true
	}
};

export const REFERENCE_CONTROL_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		label: 'referenceControl',
		optionsEndpoint: 'reference-controls',
		multiple: true
	}
};

export const COMPLIANCE_ASSESSMENT_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		label: 'complianceAssessment',
		optionsEndpoint: 'compliance-assessments',
		multiple: true
	}
};

export const PROVIDER_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'provider',
		optionsEndpoint: 'stored-libraries/provider',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		multiple: true
	}
};

export const THREAT_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		optionsEndpoint: 'threats',
		label: 'threat',
		multiple: true
	}
};

export const LIBRARY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		label: 'library',
		optionsEndpoint: 'loaded-libraries',
		multiple: true
	}
};

export const ASSET_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		optionsEndpoint: 'assets',
		label: 'asset',
		multiple: true
	}
};

export const PROCESSING_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'processings',
		label: 'processing',
		multiple: true
	}
};

export const QUALIFICATION_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'qualification',
		optionsEndpoint: 'terminologies?field_path=qualifications',
		multiple: true
	}
};

export const PERSONAL_DATA_CATEGORY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'terminologies?field_path=personal_data.category&is_visible=true',
		optionsLabelField: 'translated_name',
		label: 'category',
		browserCache: 'force-cache',
		multiple: true
	}
};
export const DATA_SUBJECT_CATEGORY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'data-subjects/category',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'dataSubjectCategory',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const SOLUTION_OWNER_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'owner',
		optionsLabelField: 'str',
		optionsValueField: 'id',
		optionsEndpoint: 'solutions/owner',
		multiple: true
	}
};

export const RISK_IMPACT_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'gravity',
		optionsEndpoint: 'risk-matrices/impact',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		multiple: true
	}
};

export const RISK_PROBABILITY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'likelihood',
		optionsEndpoint: 'risk-matrices/probability',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		multiple: true
	}
};

export const NOTIFICATION_READ_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'read',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

// Not the raw count: "is anyone else on this" is the question, and the backend turns
// it into recipient_count > 1.
export const NOTIFICATION_SHARED_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'recipients',
		options: [
			{ label: 'sharedWithOthers', value: 'true' },
			{ label: 'onlyYou', value: 'false' }
		],
		multiple: false
	}
};

// `category` is a property of the notification type, not a column: the backend
// expands it to type__in from the registry, so the options are a fixed vocabulary
// rather than an endpoint.
export const NOTIFICATION_CATEGORY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'category',
		optionsEndpoint: 'notifications/category',
		// The proxy hands back {label, value}; AutocompleteSelect defaults to `name`.
		optionsLabelField: 'label',
		optionsValueField: 'value',
		browserCache: 'force-cache',
		multiple: false
	}
};

export const IS_SELECTED_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'is_selected',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

export const IS_RECURRENT_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'is_recurrent',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

export const ENABLED_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'enabled',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

// Children of a draft (no status) or deprecated assessment, left out of the analytics summary.
export const INACTIVE_ASSESSMENT_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'inactiveAssessment',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

export const NIS2_OVERDUE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'briefingNis2Overdue',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

export const TASK_OVERDUE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'overdue',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

export const TASK_TEMPLATE_ASSIGNED_TO_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		label: 'assigned_to',
		optionsLabelField: 'str',
		optionsValueField: 'id',
		optionsEndpoint: ACTOR_FILTER_ENDPOINT,
		multiple: true
	}
};

export const AUTHOR_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		label: 'authors',
		optionsLabelField: 'str',
		optionsValueField: 'id',
		optionsEndpoint: ACTOR_FILTER_ENDPOINT,
		multiple: true
	}
};

export const USER_IS_ACTIVE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'is_active',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

export const USER_IS_THIRD_PARTY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'is_third_party',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

export const IS_TPRM_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'thirdPartyAudit',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

export const IS_ASSESSABLE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'assessable',
		options: YES_NO_OPTIONS,
		multiple: true
	}
};

export const RISK_ORIGIN_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'risk_origin',
		optionsEndpoint: 'terminologies?field_path=ro_to.risk_origin&is_visible=true',
		optionsLabelField: 'translated_name',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const FEARED_EVENT_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'feared_event',
		optionsEndpoint: 'feared-events',
		multiple: true
	}
};

export const PERTINENCE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'pertinence',
		optionsEndpoint: 'ro-to/pertinence',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const ENTITY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		label: 'entity',
		optionsEndpoint: 'entities',
		multiple: true
	}
};

export const PARENT_ENTITY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		label: 'parentEntity',
		optionsEndpoint: 'entities',
		multiple: true
	}
};

export const PROVIDER_ENTITY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		label: 'providerEntity',
		optionsEndpoint: 'entities',
		multiple: true
	}
};
export const BENEFICIARY_ENTITY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		label: 'beneficiaryEntity',
		optionsEndpoint: 'entities',
		multiple: true
	}
};
export const SOLUTION_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		label: 'solutions',
		optionsEndpoint: 'solutions',
		multiple: true
	}
};

export const ENTITY_RELATIONSHIP_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'terminologies?field_path=entity.relationship',
		optionsLabelField: 'name',
		label: 'relationship',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const TIER_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'tiers',
		optionsLabelField: 'name',
		optionsValueField: 'id',
		label: 'tier',
		multiple: true
	}
};

// Entities only: their tier is optional, and "--" lists the untiered ones.
export const ENTITY_TIER_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'tiers',
		optionsLabelField: 'name',
		optionsValueField: 'id',
		label: 'tier',
		multiple: true,
		enableDoubleDash: true
	}
};

export const TIER_SOURCE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		// Labelled on purpose: the raw values translate as generic words
		// ("assessment" reads "Audit" in French). Getters follow the current language.
		options: [
			{
				get label() {
					return m.tierSourceAssessment();
				},
				value: 'assessment'
			},
			{
				get label() {
					return m.tierSourceOverride();
				},
				value: 'override'
			},
			{
				get label() {
					return m.tierSourceManual();
				},
				value: 'manual'
			},
			{
				get label() {
					return m.tierSourceRollup();
				},
				value: 'rollup'
			}
		],
		translateOptions: false,
		label: 'source',
		multiple: true
	}
};

export const LAST_ASSESSMENT_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'entities/last_assessment_status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'lastAssessment',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const ACCREDITATION_AUTHORITY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		label: 'authority',
		optionsEndpoint: 'entities?relationship__name=accreditation_authority',
		multiple: true
	}
};

export const CURRENT_RISK_LEVEL_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'current_level',
		optionsEndpoint: 'risk-matrices/risk',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		multiple: true
	}
};

export const RESIDUAL_RISK_LEVEL_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		...CURRENT_RISK_LEVEL_FILTER.props,
		label: 'residual_level'
	}
};

export const INHERENT_RISK_LEVEL_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		...CURRENT_RISK_LEVEL_FILTER.props,
		label: 'inherent_level'
	}
};

// TODO: TEST THIS
export const CURRENT_CRITICALITY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'current_criticality',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		options: [
			{ label: '1', value: 1 },
			{ label: '2', value: 2 },
			{ label: '3', value: 3 },
			{ label: '4', value: 4 }
		],
		multiple: true,
		translateOptions: false
	}
};

// TODO: TEST THIS
export const RESIDUAL_CRITICALITY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		...CURRENT_CRITICALITY_FILTER.props,
		label: 'residual_criticality'
	}
};

export const STAKEHOLDER_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'stakeholder',
		optionsEndpoint: 'stakeholders',
		optionsLabelField: 'str',
		multiple: true
	}
};

export const FRAMEWORK_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'framework',
		// id/ref_id/name only: the full framework payload is ~10 kB a row.
		optionsEndpoint: 'frameworks?options=true',
		multiple: true
	}
};

export const LANGUAGE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'language',
		optionsEndpoint: 'stored-libraries/locale',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const DOC_TEMPLATE_LANGUAGE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'language',
		optionsEndpoint: 'document-templates/locale',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		browserCache: 'no-store',
		multiple: true
	}
};

export const ASSET_TYPE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'type',
		optionsEndpoint: 'assets/type',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const ASSET_CLASS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'asset_class',
		optionsEndpoint: 'assets/asset_class',
		multiple: true
	}
};

const ASSET_CLASS_IS_VISIBLE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'is_visible',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

const ASSET_CLASS_BUILTIN_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'builtin',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

const ASSET_IS_BUSINESS_FUNCTION_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'is_business_function',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

const ASSET_IS_INTERNET_FACING_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'isInternetFacing',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

const ASSET_IS_CROWN_JEWEL_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'isCrownJewel',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

export const REFERENCE_CONTROL_CATEGORY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'category',
		optionsEndpoint: 'reference-controls/category',
		multiple: true,
		optionsLabelField: 'label',
		browserCache: 'force-cache',
		optionsValueField: 'value'
	}
};

export const FINDINGS_ASSESSMENTS_CATEGORY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'category',
		optionsEndpoint: 'findings-assessments/category',
		multiple: true,
		optionsLabelField: 'label',
		browserCache: 'force-cache',
		optionsValueField: 'value'
	}
};

export const FINDINGS_ASSESSMENTS_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'findings-assessments/status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'status',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const STAKEHOLDER_CATEGORY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'terminologies?field_path=entity.relationship',
		optionsLabelField: 'name',
		label: 'category',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const CSF_FUNCTION_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'reference-controls/csf_function',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'csfFunction',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const APPLIED_CONTROL_CATEGORY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'category',
		optionsEndpoint: 'applied-controls/category',
		multiple: true,
		optionsLabelField: 'label',
		browserCache: 'force-cache',
		enableDoubleDash: true,
		optionsValueField: 'value'
	}
};

export const APPLIED_CONTROL_CSF_FUNCTION_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'applied-controls/csf_function',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'csfFunction',
		browserCache: 'force-cache',
		enableDoubleDash: true,
		multiple: true
	}
};

export const OWNER_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		label: 'owner',
		optionsLabelField: 'str',
		optionsValueField: 'id',
		optionsEndpoint: ACTOR_FILTER_ENDPOINT,
		multiple: true
	}
};

export const FINDINGS_OWNER_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		label: 'owner',
		optionsLabelField: 'str',
		optionsValueField: 'id',
		optionsEndpoint: ACTOR_FILTER_ENDPOINT,
		multiple: true
	}
};

export const LAST_OCCURENCE_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'last_occurrence_status',
		optionsEndpoint: 'task-templates/status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const NEXT_OCCURENCE_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'next_occurrence_status',
		optionsEndpoint: 'task-templates/status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const IS_LOADED_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'loadedLibraries',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

export const IS_UPDATE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'updateAvailable',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

export const LIBRARY_TYPE_FILTER = {
	component: AutocompleteSelect,
	props: {
		label: 'objectType',
		optionsEndpoint: 'stored-libraries/object_type',
		optionsLabelField: 'label',
		optionsValueField: 'label',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const IS_ASSIGNED_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'isAssigned',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

export const PAST_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'past',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

export const FIELD_PATH_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'field_path',
		optionsEndpoint: 'terminologies/field_path',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		multiple: true
	}
};

export const IS_CUSTOM_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'is_custom',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

export const BUILTIN_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'builtin',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

export const IS_VISIBLE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'is_visible',
		options: YES_NO_OPTIONS,
		multiple: false
	}
};

export const EVIDENCE_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'status',
		optionsEndpoint: 'evidences/status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const CONTRACT_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'status',
		optionsEndpoint: 'contracts/status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const QUICK_FORM_RESPONSE_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		label: 'status',
		optionsEndpoint: 'quick-form-responses/status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const EVIDENCE_OWNER_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		label: 'owner',
		optionsLabelField: 'str',
		optionsValueField: 'id',
		optionsEndpoint: ACTOR_FILTER_ENDPOINT,
		multiple: true,
		enableDoubleDash: true
	}
};

export const VULNERABILITY_STATUS_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'vulnerabilities/status',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'status',
		browserCache: 'force-cache',
		multiple: true
	}
};

export const VULNERABILITY_SEVERITY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		optionsEndpoint: 'vulnerabilities/severity',
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'severity',
		browserCache: 'force-cache',
		multiple: true
	}
};

// Values of Vulnerability.SLA_STATES, most urgent first.
export const VULNERABILITY_SLA_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		options: [
			{ label: 'overdue', value: 'overdue' },
			{ label: 'today', value: 'today' },
			{ label: 'caution', value: 'caution' },
			{ label: 'onTrack', value: 'on track' },
			{ label: 'excepted', value: 'excepted' },
			{ label: 'resolved', value: 'resolved' }
		],
		optionsLabelField: 'label',
		optionsValueField: 'value',
		label: 'sla',
		multiple: true
	}
};

export const SECURITY_ADVISORY_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		optionsEndpoint: 'security-advisories',
		label: 'securityAdvisory',
		multiple: true
	}
};

export const CWE_FILTER: ListViewFilterConfig = {
	component: AutocompleteSelect,
	props: {
		lazy: true,
		optionsEndpoint: 'cwes',
		label: 'cwe',
		multiple: true
	}
};

export const listViewFields = {
	folders: {
		head: ['ref_id', 'name', 'description', 'contentType', 'parentDomain', 'iamGroups', 'labels'],
		body: [
			'ref_id',
			'name',
			'description',
			'content_type',
			'parent_folder',
			'create_iam_groups',
			'filtering_labels'
		],
		filters: {
			content_type: CONTENT_TYPE_FILTER,
			filtering_labels: LABELS_FILTER
		}
	},
	perimeters: {
		head: ['ref_id', 'name', 'description', 'defaultAssignee', 'domain'],
		body: ['ref_id', 'name', 'description', 'default_assignee', 'folder'],
		optionalFields: {
			head: ['lcStatus', 'createdAt', 'updatedAt'],
			body: ['lc_status', 'created_at', 'updated_at']
		},
		filters: {
			folder: DOMAIN_FILTER,
			lc_status: PERIMETER_STATUS_FILTER,
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER
		}
	},
	'filtering-labels': {
		head: ['label', 'usage'],
		body: ['label', 'usage_count'],
		filters: {
			usage: LABEL_USAGE_FILTER
		}
	},
	'risk-matrices': {
		head: ['name', 'description', 'provider', 'domain', 'isEnabled'],
		body: ['name', 'description', 'provider', 'folder', 'is_enabled'],
		meta: ['id', 'urn'],
		filters: {
			folder: DOMAIN_FILTER,
			provider: {
				...PROVIDER_FILTER,
				props: { ...PROVIDER_FILTER.props, optionsEndpoint: 'risk-matrices/provider' }
			},
			is_enabled: {
				component: AutocompleteSelect,
				props: {
					label: 'isEnabled',
					options: YES_NO_OPTIONS,
					multiple: false
				}
			}
		}
	},
	vulnerabilities: {
		head: [
			'ref_id',
			'name',
			'status',
			'severity',
			'sla',
			'dueDate',
			'owner',
			'applied_controls',
			'folder',
			'labels'
		],
		body: [
			'ref_id',
			'name',
			'status',
			'severity',
			'state',
			'due_date',
			'owner',
			'applied_controls',
			'folder',
			'filtering_labels'
		],
		filters: {
			folder: DOMAIN_FILTER,
			filtering_labels: LABELS_FILTER,
			status: VULNERABILITY_STATUS_FILTER,
			severity: VULNERABILITY_SEVERITY_FILTER,
			state: VULNERABILITY_SLA_FILTER,
			owner: OWNER_FILTER,
			assets: ASSET_FILTER,
			security_advisories: SECURITY_ADVISORY_FILTER,
			cwes: CWE_FILTER,
			due_date: dateFilter('due_date')
		}
	},
	'risk-assessments': {
		head: [
			'ref_id',
			'name',
			'description',
			'riskMatrix',
			'status',
			'riskScenarios',
			'folder',
			'perimeter',
			'updatedAt'
		],
		body: [
			'ref_id',
			'str',
			'description',
			'risk_matrix',
			'status',
			'risk_scenarios_count',
			'folder',
			'perimeter',
			'updated_at'
		],
		optionalFields: {
			head: ['authors', 'createdAt', 'filteringLabels'],
			body: ['authors', 'created_at', 'filtering_labels']
		},
		groupBy: ['folder', 'perimeter', 'status', 'authors', 'is_locked'],
		filters: {
			folder: DOMAIN_FILTER,
			perimeter: PERIMETER_FILTER,
			status: RISK_ASSESSMENT_STATUS_FILTER,
			authors: AUTHOR_FILTER,
			due_date: dateFilter('due_date'),
			eta: dateFilter('eta'),
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER,
			filtering_labels: LABELS_FILTER
		}
	},
	threats: {
		head: ['ref_id', 'name', 'description', 'library', 'domain', 'labels'],
		body: ['ref_id', 'name', 'description', 'library', 'folder', 'filtering_labels'],
		optionalFields: {
			head: ['provider', 'createdAt', 'updatedAt'],
			body: ['provider', 'created_at', 'updated_at']
		},
		meta: ['id', 'urn'],
		filters: {
			folder: DOMAIN_FILTER,
			provider: {
				...PROVIDER_FILTER,
				props: { ...PROVIDER_FILTER.props, optionsEndpoint: 'threats/provider' }
			},
			library: LIBRARY_FILTER,
			filtering_labels: LABELS_FILTER,
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER
		}
	},
	'security-advisories': {
		head: [
			'ref_id',
			'name',
			'source',
			'description',
			'cvssBaseScore',
			'epssScore',
			'isActivelyExploited',
			'publishedDate',
			'domain',
			'labels'
		],
		body: [
			'ref_id',
			'name',
			'source',
			'description',
			'cvss_base_score',
			'epss_score',
			'is_actively_exploited',
			'published_date',
			'folder',
			'filtering_labels'
		],
		meta: ['id', 'urn'],
		filters: {
			folder: DOMAIN_FILTER,
			source: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'security-advisories/source',
					optionsLabelField: 'label',
					optionsValueField: 'value',
					label: 'source',
					browserCache: 'force-cache',
					multiple: true
				}
			},
			filtering_labels: LABELS_FILTER,
			published_date: dateFilter('published_date')
		}
	},
	cwes: {
		head: ['ref_id', 'name', 'description', 'library', 'domain', 'labels'],
		body: ['ref_id', 'name', 'description', 'library', 'folder', 'filtering_labels'],
		meta: ['id', 'urn'],
		filters: {
			folder: DOMAIN_FILTER,
			filtering_labels: LABELS_FILTER
		}
	},
	'risk-scenarios': {
		head: [
			'ref_id',
			'threats',
			'name',
			'owner',
			'targetTreatmentDate',
			'inherentLevel',
			'existingAppliedControls',
			'currentLevel',
			'withinTolerance',
			'extraAppliedControls',
			'residualLevel',
			'treatment',
			'riskAssessment'
		],
		body: [
			'ref_id',
			'threats',
			'name',
			'owner',
			'target_treatment_date',
			'inherent_level',
			'existing_applied_controls',
			'current_level',
			'within_tolerance',
			'applied_controls',
			'residual_level',
			'treatment',
			'risk_assessment'
		],
		optionalFields: {
			head: ['assets', 'qualifications', 'createdAt', 'updatedAt'],
			body: ['assets', 'qualifications', 'created_at', 'updated_at']
		},
		groupBy: ['folder', 'perimeter', 'risk_assessment', 'treatment', 'owner'],
		filters: {
			folder: DOMAIN_FILTER,
			perimeter: PERIMETER_FILTER,
			treatment: TREATMENT_FILTER,
			risk_assessment: RISK_ASSESSMENT_FILTER,
			owner: OWNER_FILTER,
			threats: THREAT_FILTER,
			assets: ASSET_FILTER,
			current_level: CURRENT_RISK_LEVEL_FILTER,
			residual_level: RESIDUAL_RISK_LEVEL_FILTER,
			within_tolerance: RISK_TOLERANCE_FILTER,
			top_level: TOP_RISK_LEVEL_FILTER,
			inactive_assessment: INACTIVE_ASSESSMENT_FILTER,
			qualifications: QUALIFICATION_FILTER,
			target_treatment_date: dateFilter('target_treatment_date'),
			filtering_labels: LABELS_FILTER,
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER
		}
	},
	'risk-acceptances': {
		head: ['name', 'description', 'riskScenarios'],
		body: ['name', 'description', 'risk_scenarios'],
		// State is shown as a badge on the name column, so the column is opt-in.
		optionalFields: {
			head: ['ref_id', 'state'],
			body: ['ref_id', 'state']
		},
		filters: {
			folder: DOMAIN_FILTER,
			state: STATE_FILTER,
			approver: APPROVER_FILTER,
			expiry_date: dateFilter('expiry_date')
		}
	},
	'validation-flows': {
		head: [
			'ref_id',
			'status',
			'createdAt',
			'requester',
			'validationDeadline',
			'approvers',
			'linkedModels',
			'labels',
			'domain'
		],
		body: [
			'ref_id',
			'status',
			'created_at',
			'requester',
			'validation_deadline',
			'current_approvers',
			'linked_models',
			'filtering_labels',
			'folder'
		],
		filters: {
			folder: DOMAIN_FILTER,
			status: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'validation-flows/status',
					optionsLabelField: 'label',
					optionsValueField: 'value',
					label: 'status',
					browserCache: 'force-cache',
					multiple: true
				}
			},
			requester: REQUESTER_FILTER,
			approver: APPROVER_FILTER,
			linked_models: LINKED_MODELS_FILTER,
			filtering_labels: LABELS_FILTER,
			validation_deadline: dateFilter('validation_deadline'),
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER
		}
	},
	'applied-controls': {
		head: [
			'ref_id',
			'name',
			'assets',
			'priority',
			'status',
			'owner',
			'category',
			'csfFunction',
			'eta',
			'domain',
			'controlImpact',
			'effort',
			'linkedModels',
			'labels'
		],
		body: [
			'ref_id',
			'name',
			'assets',
			'priority',
			'status',
			'owner',
			'category',
			'csf_function',
			'eta',
			'folder',
			'control_impact',
			'effort',
			'linked_models',
			'filtering_labels'
		],
		optionalFields: {
			head: [
				'commitmentState',
				'committedDate',
				'progress',
				'startDate',
				'expiryDate',
				'createdAt',
				'updatedAt'
			],
			body: [
				'commitment_state',
				'committed_eta',
				'progress_field',
				'start_date',
				'expiry_date',
				'created_at',
				'updated_at'
			]
		},
		groupBy: ['folder', 'status', 'category', 'priority', 'csf_function', 'owner'],
		filters: {
			folder: DOMAIN_FILTER,
			commitment_state: COMMITMENT_STATE_FILTER,
			status: APPLIED_CONTROL_STATUS_FILTER,
			assets: ASSET_FILTER,
			category: APPLIED_CONTROL_CATEGORY_FILTER,
			csf_function: APPLIED_CONTROL_CSF_FUNCTION_FILTER,
			priority: PRIORITY_FILTER,
			effort: EFFORT_FILTER,
			control_impact: APPLIED_CONTROL_IMPACT_FILTER,
			filtering_labels: LABELS_FILTER,
			reference_control: REFERENCE_CONTROL_FILTER,
			linked_risk_assessments: RISK_ASSESSMENT_FILTER,
			linked_risk_scenarios: LINKED_RISK_SCENARIO_FILTER,
			eta: dateFilter('eta'),
			start_date: dateFilter('start_date'),
			expiry_date: dateFilter('expiry_date'),
			is_assigned: IS_ASSIGNED_FILTER,
			owner: OWNER_FILTER,
			linked_models: APPLIED_CONTROL_LINKED_MODELS_FILTER,
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER
		}
	},
	policies: {
		head: [
			'ref_id',
			'name',
			'priority',
			'status',
			'csfFunction',
			'eta',
			'owner',
			'domain',
			'referenceControl'
		],
		body: [
			'ref_id',
			'name',
			'priority',
			'status',
			'csf_function',
			'eta',
			'owner',
			'folder',
			'reference_control'
		],
		optionalFields: {
			head: ['startDate', 'expiryDate', 'createdAt', 'updatedAt'],
			body: ['start_date', 'expiry_date', 'created_at', 'updated_at']
		},
		filters: {
			folder: DOMAIN_FILTER,
			status: APPLIED_CONTROL_STATUS_FILTER,
			csf_function: CSF_FUNCTION_FILTER,
			owner: OWNER_FILTER,
			priority: PRIORITY_FILTER,
			eta: dateFilter('eta'),
			expiry_date: dateFilter('expiry_date'),
			start_date: dateFilter('start_date'),
			linked_models: APPLIED_CONTROL_LINKED_MODELS_FILTER,
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER
		}
	},
	'reference-controls': {
		head: [
			'ref_id',
			'name',
			'description',
			'category',
			'csfFunction',
			'provider',
			'domain',
			'labels'
		],
		body: [
			'ref_id',
			'name',
			'description',
			'category',
			'csf_function',
			'provider',
			'folder',
			'filtering_labels'
		],
		optionalFields: {
			head: ['createdAt', 'updatedAt'],
			body: ['created_at', 'updated_at']
		},
		meta: ['id', 'urn'],
		filters: {
			folder: DOMAIN_FILTER,
			category: REFERENCE_CONTROL_CATEGORY_FILTER,
			provider: {
				...PROVIDER_FILTER,
				props: { ...PROVIDER_FILTER.props, optionsEndpoint: 'reference-controls/provider' }
			},
			csf_function: CSF_FUNCTION_FILTER,
			filtering_labels: LABELS_FILTER,
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER
		}
	},
	assets: {
		head: [
			'ref_id',
			'name',
			'type',
			'securityObjectives',
			'disasterRecoveryObjectives',
			'owner',
			'domain',
			'labels'
		],
		body: [
			'ref_id',
			'name',
			'type',
			'security_objectives',
			'disaster_recovery_objectives',
			'owner',
			'folder',
			'filtering_labels'
		],
		optionalFields: {
			head: [
				'assetClass',
				'lifecycleStage',
				'securityTier',
				'isInternetFacing',
				'isCrownJewel',
				'referenceLink',
				'createdAt',
				'updatedAt'
			],
			body: [
				'asset_class',
				'lifecycle_stage',
				'security_tier',
				'is_internet_facing',
				'is_crown_jewel',
				'reference_link',
				'created_at',
				'updated_at'
			]
		},
		groupBy: [
			'folder',
			'type',
			'asset_class',
			'lifecycle_stage',
			'security_tier',
			'is_crown_jewel'
		],
		filters: {
			folder: DOMAIN_FILTER,
			type: ASSET_TYPE_FILTER,
			filtering_labels: LABELS_FILTER,
			asset_class: ASSET_CLASS_FILTER,
			lifecycle_stage: ASSET_LIFECYCLE_STAGE_FILTER,
			security_tier: ASSET_SECURITY_TIER_FILTER,
			is_internet_facing: ASSET_IS_INTERNET_FACING_FILTER,
			is_crown_jewel: ASSET_IS_CROWN_JEWEL_FILTER,
			is_business_function: ASSET_IS_BUSINESS_FUNCTION_FILTER,
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER
		}
	},
	'asset-class': {
		head: ['name', 'parentAssetClass', 'description', 'translations', 'isVisible', 'builtin'],
		body: [
			'translated_name',
			'parent',
			'translated_description',
			'translations',
			'is_visible',
			'builtin'
		],
		filters: {
			is_visible: ASSET_CLASS_IS_VISIBLE_FILTER,
			builtin: ASSET_CLASS_BUILTIN_FILTER
		}
	},
	users: {
		head: [
			'email',
			'firstName',
			'lastName',
			'userGroups',
			'idpGroups',
			'teamUserGroups',
			'isActive',
			'expiryDate',
			'keep_local_login',
			'canConnectApps',
			'canUsePat',
			'is_third_party',
			'hasMfaEnabled'
		],
		body: [
			'email',
			'first_name',
			'last_name',
			'user_groups',
			'idp_groups',
			'team_user_groups',
			'is_active',
			'expiry_date',
			'keep_local_login',
			'can_connect_apps',
			'can_use_pat',
			'is_third_party',
			'has_mfa_enabled'
		],
		optionalFields: { head: ['observation'], body: ['observation'] },
		hasDescription: false,
		filters: {
			is_active: USER_IS_ACTIVE_FILTER,
			is_third_party: USER_IS_THIRD_PARTY_FILTER
		}
	},
	teams: {
		head: ['name', 'description', 'teamEmail', 'userGroups'],
		body: ['name', 'description', 'team_email', 'user_groups']
	},
	'user-groups': {
		head: ['domain', 'name', 'users', 'teams', 'idpGroups'],
		body: ['folder', 'name', 'user_count', 'team_count', 'idp_group_count'],
		meta: ['id', 'builtin'],
		// The role is part of the name, which the search box matches.
		filters: {
			folder: DOMAIN_FILTER
		}
	},
	'idp-groups': {
		head: ['name', 'userGroups'],
		body: ['name', 'user_groups']
	},
	'service-accounts': {
		head: [
			'name',
			'identitySource',
			'clientId',
			'secretPreview',
			'isActive',
			'expiryDate',
			'createdAt'
		],
		body: [
			'name',
			'identity_source',
			'client_id',
			'secret_preview',
			'is_active',
			'expiry_date',
			'created_at'
		]
	},
	'identity-providers': {
		head: ['name', 'providerId', 'clientId'],
		body: ['name', 'provider_id', 'client_id']
	},
	roles: {
		head: ['name', 'description'],
		body: ['name', 'description']
	},
	'role-assignments': {
		head: ['user', 'userGroup', 'role', 'perimeter', 'isRecursive'],
		body: ['user', 'user_group', 'role', 'perimeter_folders', 'is_recursive']
	},
	frameworks: {
		head: ['name', 'description', 'provider', 'complianceAssessments', 'domain'],
		body: ['name', 'description', 'provider', 'compliance_assessments', 'folder'],
		meta: ['id', 'urn'],
		filters: {
			folder: DOMAIN_FILTER,
			provider: {
				...PROVIDER_FILTER,
				props: { ...PROVIDER_FILTER.props, optionsEndpoint: 'frameworks/provider' }
			}
		}
	},
	'quick-forms': {
		head: ['name', 'useItWhen', 'formEffects', 'provider', 'pages', 'quickFormResponses', 'domain'],
		body: ['name', 'use_when', 'guide', 'provider', 'pages_count', 'responses_count', 'folder'],
		meta: ['id', 'urn'],
		filters: {
			folder: DOMAIN_FILTER
		}
	},
	'quick-form-publications': {
		head: ['name', 'quickForm', 'submissionFolder', 'audienceGroups', 'enabled', 'domain'],
		body: ['name', 'quick_form', 'submission_folder', 'audience_groups', 'enabled', 'folder'],
		meta: ['id'],
		filters: {
			folder: DOMAIN_FILTER
		}
	},
	'quick-form-responses': {
		head: ['ref_id', 'name', 'quickForm', 'status', 'score', 'respondents', 'dueDate', 'domain'],
		body: ['ref_id', 'name', 'quick_form', 'status', 'score', 'respondents', 'due_date', 'folder'],
		meta: ['id', 'status'],
		filters: {
			folder: DOMAIN_FILTER,
			status: QUICK_FORM_RESPONSE_STATUS_FILTER
		}
	},
	'compliance-assessments': {
		head: [
			'ref_id',
			'name',
			'version',
			'framework',
			'folder',
			'perimeter',
			'reviewProgress',
			'createdAt',
			'updatedAt'
		],
		body: [
			'ref_id',
			'name',
			'version',
			'framework',
			'folder',
			'perimeter',
			'progress',
			'created_at',
			'updated_at'
		],
		optionalFields: {
			head: ['status', 'authors', 'filteringLabels'],
			body: ['status', 'authors', 'filtering_labels']
		},
		groupBy: ['folder', 'perimeter', 'framework', 'status', 'authors', 'is_locked'],
		filters: {
			folder: DOMAIN_FILTER,
			perimeter: PERIMETER_FILTER,
			framework: FRAMEWORK_FILTER,
			status: COMPLIANCE_ASSESSMENT_STATUS_FILTER,
			is_tprm: IS_TPRM_FILTER,
			authors: AUTHOR_FILTER,
			due_date: dateFilter('due_date'),
			eta: dateFilter('eta'),
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER,
			filtering_labels: LABELS_FILTER
		}
	},
	'requirement-assessments': {
		head: ['assessable', 'name', 'description', 'complianceAssessment', 'perimeter', 'result'],
		body: ['assessable', 'name', 'description', 'compliance_assessment', 'perimeter', 'result'],
		breadcrumb_link_disabled: true,
		filters: {
			compliance_assessment: COMPLIANCE_ASSESSMENT_FILTER,
			requirement__assessable: IS_ASSESSABLE_FILTER,
			result: REQUIREMENT_ASSESSMENT_RESULT_FILTER,
			compliance_assessment__perimeter: PERIMETER_FILTER,
			inactive_assessment: INACTIVE_ASSESSMENT_FILTER
		}
	},
	evidences: {
		head: ['name', 'folder', 'owner', 'status', 'updatedAt', 'labels', 'appliedControls'],
		body: [
			'name',
			'folder',
			'owner',
			'status',
			'updated_at',
			'filtering_labels',
			'applied_controls'
		],
		optionalFields: {
			head: ['ref_id', 'createdAt'],
			body: ['ref_id', 'created_at']
		},
		filters: {
			folder: DOMAIN_FILTER,
			filtering_labels: LABELS_FILTER,
			status: EVIDENCE_STATUS_FILTER,
			owner: EVIDENCE_OWNER_FILTER,
			expiry_date: dateFilter('expiry_date'),
			expired: {
				component: AutocompleteSelect,
				props: { label: 'expired', options: YES_NO_OPTIONS, multiple: false }
			},
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER
		}
	},
	'evidence-revisions': {
		head: ['version', 'evidence', 'file', 'size', 'updatedAt'],
		body: ['version', 'evidence', 'attachment', 'size', 'updated_at'],
		filters: {
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER
		}
	},
	'document-revisions': {
		head: ['versionNumber', 'status', 'author', 'changeSummary', 'createdAt'],
		body: ['version_number', 'status_display', 'author', 'change_summary', 'created_at']
	},
	'document-containers': {
		head: [
			'refId',
			'name',
			'documentType',
			'status',
			'reviewProgress',
			'classification',
			'domain',
			'labels'
		],
		body: [
			'ref_id',
			'name',
			'document_type',
			'status',
			'progress',
			'classification',
			'folder',
			'filtering_labels'
		],
		optionalFields: {
			head: ['source'],
			body: ['source']
		},
		filters: {
			folder: DOMAIN_FILTER,
			document_type: DOCUMENT_TYPE_FILTER,
			source: DOCUMENT_SOURCE_FILTER,
			status: DOCUMENT_STATUS_FILTER,
			classification: CLASSIFICATION_FILTER,
			filtering_labels: LABELS_FILTER
		}
	},
	'document-templates': {
		head: ['name', 'refId', 'documentType', 'provider', 'language', 'builtin', 'domain'],
		body: ['name', 'ref_id', 'document_type', 'provider', 'locale', 'builtin', 'folder'],
		meta: ['id', 'builtin'],
		filters: {
			folder: DOMAIN_FILTER,
			document_type: DOCUMENT_TYPE_FILTER,
			locale: DOC_TEMPLATE_LANGUAGE_FILTER,
			builtin: BUILTIN_FILTER
		}
	},
	techniques: {
		head: ['ref_id', 'name', 'description'],
		body: ['ref_id', 'name', 'description']
	},
	'managed-documents': {
		head: ['name', 'documentType', 'locale', 'domain'],
		body: ['name', 'document_type', 'locale', 'folder']
	},
	requirements: {
		head: ['ref_id', 'name', 'description', 'framework'],
		body: ['ref_id', 'name', 'description', 'framework'],
		meta: ['id', 'urn']
	},
	libraries: {
		head: ['provider', 'name', 'description', 'language', 'overview'],
		body: ['provider', 'name', 'description', 'locales', 'objects_meta']
	},
	'stored-libraries': {
		head: [
			'provider',
			'builtin',
			'ref_id',
			'name',
			'description',
			'language',
			'overview',
			'publication_date'
		],
		body: [
			'provider',
			'builtin',
			'ref_id',
			'name',
			'description',
			'locales',
			'overview',
			'publication_date'
		],
		filters: {
			locale: LANGUAGE_FILTER,
			provider: PROVIDER_FILTER,
			object_type: LIBRARY_TYPE_FILTER,
			is_loaded: IS_LOADED_FILTER,
			is_custom: IS_CUSTOM_FILTER,
			filtering_labels: LIBRARY_LABELS_FILTER,
			is_update: IS_UPDATE_FILTER
		}
	},
	'sso-settings': {
		head: ['name', 'provider', 'providerId'],
		body: ['name', 'provider', 'provider_id']
	},
	'requirement-mapping-sets': {
		head: ['sourceFramework', 'targetFramework'],
		body: ['source_framework', 'target_framework'],
		filters: {
			provider: {
				...PROVIDER_FILTER,
				props: { ...PROVIDER_FILTER.props, optionsEndpoint: 'requirement-mapping-sets/provider' }
			}
		}
	},
	entities: {
		head: [
			'refId',
			'name',
			'tier',
			'description',
			'domain',
			'parentEntity',
			'relationship',
			'lastAssessment',
			'defaultCriticality'
		],
		body: [
			'ref_id',
			'name',
			'tier',
			'description',
			'folder',
			'parent_entity',
			'relationship',
			'last_assessment_status',
			'default_criticality'
		],
		optionalFields: {
			head: [
				'isActive',
				'tierSetAt',
				'lastAssessmentDate',
				'filteringLabels',
				'referenceLink',
				'createdAt',
				'updatedAt'
			],
			body: [
				'is_active',
				'tier_set_at',
				'last_assessment_date',
				'filtering_labels',
				'reference_link',
				'created_at',
				'updated_at'
			]
		},
		filters: {
			folder: DOMAIN_FILTER,
			parent_entity: PARENT_ENTITY_FILTER,
			relationship: ENTITY_RELATIONSHIP_FILTER,
			tier: ENTITY_TIER_FILTER,
			is_active: USER_IS_ACTIVE_FILTER,
			last_assessment_status: LAST_ASSESSMENT_STATUS_FILTER,
			filtering_labels: LABELS_FILTER,
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER
		}
	},
	'entity-assessments': {
		head: [
			'name',
			'entity',
			'audit',
			'status',
			'assignmentStatus',
			'completion',
			// Not the shared `reviewProgress` key ("Progress"), which would be
			// ambiguous next to Completion; the audits table keeps that wording.
			'auditReviewProgress',
			'dueDate',
			'conclusion',
			'folder'
		],
		body: [
			'name',
			'entity',
			'compliance_assessment',
			'status',
			'assignment_status',
			'completion',
			'review_progress',
			'due_date',
			'conclusion',
			'folder'
		],
		optionalFields: {
			head: ['ref_id', 'perimeter', 'authors', 'expiryDate', 'filteringLabels'],
			body: ['ref_id', 'perimeter', 'authors', 'expiry_date', 'filtering_labels']
		},
		filters: {
			perimeter: PERIMETER_FILTER,
			entity: ENTITY_FILTER,
			status: COMPLIANCE_ASSESSMENT_STATUS_FILTER,
			assignment_status: ENTITY_ASSESSMENT_ASSIGNMENT_STATUS_FILTER,
			conclusion: ENTITY_ASSESSMENT_CONCLUSION_FILTER,
			due_date: dateFilter('due_date'),
			expiry_date: dateFilter('expiry_date'),
			filtering_labels: LABELS_FILTER
		}
	},
	solutions: {
		head: ['refId', 'name', 'description', 'providerEntity', 'tier', 'labels'],
		body: ['ref_id', 'name', 'description', 'provider_entity', 'tier', 'filtering_labels'],
		optionalFields: {
			head: ['isActive', 'createdAt', 'updatedAt'],
			body: ['is_active', 'created_at', 'updated_at']
		},
		filters: {
			provider_entity: ENTITY_FILTER,
			tier: ENTITY_TIER_FILTER,
			is_active: USER_IS_ACTIVE_FILTER,
			filtering_labels: LABELS_FILTER,
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER
		}
	},
	contracts: {
		head: [
			'refId',
			'name',
			'description',
			'status',
			'startDate',
			'endDate',
			'annualExpense',
			'providerEntity',
			'beneficiaryEntity',
			'solutions'
		],
		body: [
			'ref_id',
			'name',
			'description',
			'status',
			'start_date',
			'end_date',
			'annual_expense',
			'provider_entity',
			'beneficiary_entity',
			'solutions'
		],
		filters: {
			status: CONTRACT_STATUS_FILTER,
			provider_entity: PROVIDER_ENTITY_FILTER,
			beneficiary_entity: BENEFICIARY_ENTITY_FILTER,
			solutions: SOLUTION_FILTER,
			start_date: dateFilter('start_date'),
			end_date: dateFilter('end_date')
		}
	},
	tiers: {
		head: ['name', 'rank', 'color', 'isVisible', 'entitiesCount'],
		body: ['name', 'rank', 'hexcolor', 'is_visible', 'entities_count']
	},
	'entity-tier-changes': {
		head: ['createdAt', 'tier', 'previousTier', 'source', 'changedBy', 'note', 'entity'],
		body: ['created_at', 'tier', 'previous_tier', 'source', 'changed_by', 'note', 'entity'],
		filters: {
			tier: TIER_FILTER,
			source: TIER_SOURCE_FILTER
		}
	},
	'entity-ebios-criteria-changes': {
		head: [
			'createdAt',
			'criticality',
			'previousCriticality',
			'ebiosCalculation',
			'previousEbiosCalculation',
			'source',
			'changedBy',
			'entity'
		],
		body: [
			'created_at',
			'criticality',
			'previous_criticality',
			'calculation',
			'previous_calculation',
			'source',
			'changed_by',
			'entity'
		],
		filters: {
			source: TIER_SOURCE_FILTER
		}
	},
	'asset-tier-changes': {
		head: ['createdAt', 'tier', 'previousTier', 'source', 'changedBy', 'note', 'asset'],
		body: ['created_at', 'tier', 'previous_tier', 'source', 'changed_by', 'note', 'asset'],
		filters: {
			tier: ASSET_SECURITY_TIER_FILTER,
			source: TIER_SOURCE_FILTER
		}
	},
	'solution-tier-changes': {
		head: ['createdAt', 'tier', 'previousTier', 'source', 'changedBy', 'note', 'solution'],
		body: ['created_at', 'tier', 'previous_tier', 'source', 'changed_by', 'note', 'solution'],
		filters: {
			tier: TIER_FILTER,
			source: TIER_SOURCE_FILTER
		}
	},
	'dpia-requirement-changes': {
		head: ['createdAt', 'dpiaRequired', 'previously', 'source', 'changedBy', 'note', 'processing'],
		body: [
			'created_at',
			'dpia_required',
			'previous_dpia_required',
			'source',
			'changed_by',
			'note',
			'processing'
		],
		filters: {
			source: DPIA_REQUIREMENT_SOURCE_FILTER
		}
	},
	'entity-scores': {
		head: ['provider', 'score', 'normalizedScore', 'grade', 'asOf', 'entity'],
		body: ['provider', 'score', 'normalized_score', 'grade', 'as_of', 'entity'],
		optionalFields: {
			head: ['scaleMaximum', 'link', 'labels'],
			body: ['scale_max', 'url', 'filtering_labels']
		},
		filters: {
			entity: ENTITY_FILTER
		}
	},
	representatives: {
		head: ['email', 'entity', 'role', 'preferredRepresentative'],
		body: ['email', 'entity', 'role', 'is_preferred'],
		filters: {
			entity: ENTITY_FILTER
		}
	},
	'business-impact-analysis': {
		head: ['name', 'perimeter', 'folder', 'status'],
		body: ['name', 'perimeter', 'folder', 'status'],
		optionalFields: {
			head: ['ref_id', 'createdAt', 'updatedAt', 'filteringLabels'],
			body: ['ref_id', 'created_at', 'updated_at', 'filtering_labels']
		},
		filters: {
			folder: DOMAIN_FILTER,
			perimeter: PERIMETER_FILTER,
			status: RISK_ASSESSMENT_STATUS_FILTER,
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER,
			filtering_labels: LABELS_FILTER
		}
	},
	'asset-assessments': {
		head: [
			'refId',
			'asset',
			'folder',
			'bia',
			'childrenAssets',
			'extraDependencies',
			'associatedControls',
			'recoveryDocumented',
			'recoveryTested',
			'recoveryTargetsMet'
		],
		body: [
			'asset_ref_id',
			'asset',
			'asset_folder',
			'bia',
			'children_assets',
			'dependencies',
			'associated_controls',
			'recovery_documented',
			'recovery_tested',
			'recovery_targets_met'
		]
	},
	'escalation-thresholds': {
		head: ['pointInTime', 'assetAssessment', 'qualiImpact', 'impactOn', 'justification'],
		body: ['get_human_pit', 'asset_assessment', 'quali_impact', 'qualifications', 'justification']
	},
	'dora-incident-reports': {
		head: [
			'incident',
			'incidentSubmission',
			'reportCurrency',
			'submittingEntity',
			'folder',
			'createdAt'
		],
		body: [
			'incident',
			'incident_submission',
			'report_currency',
			'submitting_entity',
			'folder',
			'created_at'
		],
		filters: {
			folder: DOMAIN_FILTER,
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER
		}
	},
	processings: {
		head: [
			'refId',
			'name',
			'description',
			'status',
			'processingRole',
			'processingNature',
			'labels',
			'folder'
		],
		body: [
			'ref_id',
			'name',
			'description',
			'status',
			'role',
			'nature',
			'filtering_labels',
			'folder'
		],
		optionalFields: {
			head: [
				'processingControllers',
				'personalDataCategories',
				'dataSubjectCategories',
				'dpiaRequired',
				'updatedAt'
			],
			body: [
				'controllers',
				'personal_data_categories',
				'data_subject_categories',
				'dpia_required',
				'updated_at'
			]
		},
		filters: {
			folder: DOMAIN_FILTER,
			assigned_to: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'processings/assigned_to',
					optionsLabelField: 'str',
					label: 'assignedTo',
					multiple: true
				}
			},
			status: PROCESSING_STATUS_FILTER,
			role: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'processings/role',
					optionsLabelField: 'label',
					optionsValueField: 'value',
					label: 'processingRole',
					browserCache: 'force-cache',
					multiple: true
				}
			},
			controllers: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'entities',
					label: 'processingControllers',
					multiple: true
				}
			},
			nature: PROCESSING_NATURE_FILTER,
			dpia_required: DPIA_REQUIRED_FILTER,
			personal_data__category: PERSONAL_DATA_CATEGORY_FILTER,
			data_subjects__category: DATA_SUBJECT_CATEGORY_FILTER,
			filtering_labels: LABELS_FILTER,
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER
		}
	},
	'right-requests': {
		head: ['refId', 'name', 'requestType', 'status', 'owner', 'requestedOn', 'dueDate', 'folder'],
		body: [
			'ref_id',
			'name',
			'request_type',
			'status',
			'owner',
			'requested_on',
			'due_date',
			'folder'
		],
		filters: {
			folder: DOMAIN_FILTER,
			owner: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'right-requests/owner',
					optionsLabelField: 'str',
					label: 'owner',
					multiple: true
				}
			},
			request_type: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'right-requests/request_type',
					optionsLabelField: 'label',
					optionsValueField: 'value',
					label: 'requestType',
					multiple: true
				}
			},
			status: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'right-requests/status',
					optionsLabelField: 'label',
					optionsValueField: 'value',
					label: 'status',
					multiple: true
				}
			},
			processings: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'processings',
					label: 'processings',
					multiple: true
				}
			},
			due_date: dateFilter('due_date')
		}
	},
	'data-breaches': {
		head: [
			'refId',
			'name',
			'discoveredOn',
			'breachType',
			'riskLevel',
			'status',
			'affectedSubjectsCount',
			'folder'
		],
		body: [
			'ref_id',
			'name',
			'discovered_on',
			'breach_type',
			'risk_level',
			'status',
			'affected_subjects_count',
			'folder'
		],
		filters: {
			folder: DOMAIN_FILTER,
			breach_type: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'data-breaches/breach_type',
					optionsLabelField: 'label',
					optionsValueField: 'value',
					label: 'breachType',
					multiple: true
				}
			},
			risk_level: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'data-breaches/risk_level',
					optionsLabelField: 'label',
					optionsValueField: 'value',
					label: 'riskLevel',
					multiple: true
				}
			},
			status: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'data-breaches/status',
					optionsLabelField: 'label',
					optionsValueField: 'value',
					label: 'status',
					multiple: true
				}
			},
			affected_processings: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'processings',
					label: 'affectedProcessings',
					multiple: true
				}
			},
			discovered_on: dateFilter('discovered_on', { isDateTime: true }),
			authority_notified_on: dateFilter('authority_notified_on', { isDateTime: true })
		}
	},
	purposes: {
		head: ['legalBasis', 'isMain', 'description', 'customName', 'processing'],
		body: ['legal_basis', 'is_main', 'description', 'name', 'processing'],
		filters: {
			processing: PROCESSING_FILTER,
			legal_basis: LEGAL_BASIS_FILTER
		}
	},
	'personal-data': {
		head: [
			'category',
			'isSensitive',
			'retention',
			'deletionPolicy',
			'customName',
			'assets',
			'processing'
		],
		body: [
			'category',
			'is_sensitive',
			'retention',
			'deletion_policy',
			'name',
			'assets',
			'processing'
		],
		filters: {
			processing: PROCESSING_FILTER,
			category: PERSONAL_DATA_CATEGORY_FILTER,
			deletion_policy: { hide: true } as ListViewFilterConfig,
			is_sensitive: { hide: true } as ListViewFilterConfig
		}
	},
	'data-subjects': {
		head: ['category', 'description', 'customName'],
		body: ['category', 'description', 'name']
	},
	'data-recipients': {
		head: ['category', 'description', 'customName'],
		body: ['category', 'description', 'name']
	},
	'data-contractors': {
		head: ['entity', 'relationshipType', 'country', 'customName', 'documentationLink'],
		body: ['entity', 'relationship_type', 'country', 'name', 'documentation_link']
	},
	'data-transfers': {
		head: ['entity', 'country', 'transferMechanism', 'customName', 'documentationLink'],
		body: ['entity', 'country', 'transfer_mechanism', 'name', 'documentation_link'],
		filters: {
			transfer_mechanism: { hide: true } as ListViewFilterConfig
		}
	},
	'ebios-rm': {
		head: [
			'refId',
			'name',
			'description',
			'domain',
			'status',
			'quotationMethod',
			'createdAt',
			'updatedAt'
		],
		body: [
			'ref_id',
			'name',
			'description',
			'folder',
			'status',
			'quotation_method_display',
			'created_at',
			'updated_at'
		],
		optionalFields: {
			head: ['classification', 'filteringLabels'],
			body: ['classification', 'filtering_labels']
		},
		filters: {
			folder: DOMAIN_FILTER,
			classification: CLASSIFICATION_FILTER,
			status: RISK_ASSESSMENT_STATUS_FILTER,
			authors: AUTHOR_FILTER,
			due_date: dateFilter('due_date'),
			eta: dateFilter('eta'),
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER,
			filtering_labels: LABELS_FILTER
		}
	},
	'feared-events': {
		head: ['selected', 'refId', 'name', 'assets', 'description', 'qualifications', 'gravity'],
		body: ['is_selected', 'ref_id', 'name', 'assets', 'description', 'qualifications', 'gravity'],
		filters: {
			assets: ASSET_FILTER,
			qualifications: QUALIFICATION_FILTER,
			gravity: RISK_IMPACT_FILTER,
			is_selected: IS_SELECTED_FILTER
		}
	},
	'ro-to': {
		head: ['isSelected', 'riskOrigin', 'targetObjective', 'fearedEvents', 'pertinence'],
		body: ['is_selected', 'risk_origin', 'target_objective', 'feared_events', 'pertinence'],
		filters: {
			is_selected: IS_SELECTED_FILTER,
			risk_origin: RISK_ORIGIN_FILTER,
			feared_events: FEARED_EVENT_FILTER,
			pertinence: PERTINENCE_FILTER
		}
	},
	stakeholders: {
		head: [
			'is_selected',
			'entity',
			'category',
			'current_criticality',
			'applied_controls',
			'residual_criticality'
		],
		body: [
			'is_selected',
			'entity',
			'category',
			'current_criticality',
			'applied_controls',
			'residual_criticality'
		],
		filters: {
			is_selected: IS_SELECTED_FILTER,
			entity: ENTITY_FILTER,
			category: STAKEHOLDER_CATEGORY_FILTER
		}
	},
	'strategic-scenarios': {
		head: [
			'ref_id',
			'name',
			'description',
			'ro_to_couple',
			'fearedEvents',
			'focusedFearedEvent',
			'attackPaths',
			'gravity'
		],
		body: [
			'ref_id',
			'name',
			'description',
			'ro_to_couple',
			'feared_events',
			'focused_feared_event',
			'attack_paths',
			'gravity'
		],
		filters: {
			gravity: RISK_IMPACT_FILTER
		}
	},
	'attack-paths': {
		head: [
			'is_selected',
			'ref_id',
			'name',
			'risk_origin',
			'target_objective',
			'stakeholders',
			'description'
		],
		body: [
			'is_selected',
			'ref_id',
			'name',
			'risk_origin',
			'target_objective',
			'stakeholders',
			'description'
		],
		filters: {
			is_selected: IS_SELECTED_FILTER,
			stakeholders: STAKEHOLDER_FILTER
		}
	},
	'operational-scenarios': {
		head: [
			'is_selected',
			'refId',
			'strategicScenario',
			'attackPath',
			'operatingModes',
			'operatingModesDescription',
			'likelihood'
		],
		body: [
			'is_selected',
			'ref_id',
			'strategic_scenario',
			'attack_path',
			'operating_modes',
			'operating_modes_description',
			'likelihood'
		],
		filters: {
			threats: THREAT_FILTER,
			likelihood: RISK_PROBABILITY_FILTER,
			is_selected: IS_SELECTED_FILTER
		}
	},
	'threat-models': {
		head: ['ref_id', 'name', 'description', 'catalog', 'nodeCount', 'domain'],
		body: ['ref_id', 'name', 'description', 'catalog', 'node_count', 'folder'],
		optionalFields: {
			head: ['filteringLabels'],
			body: ['filtering_labels']
		},
		filters: {
			folder: DOMAIN_FILTER,
			filtering_labels: LABELS_FILTER
		}
	},
	'elementary-actions': {
		head: ['ref_id', 'folder', '', 'name', 'attack_stage', 'technique', 'threat'],
		body: ['ref_id', 'folder', 'icon_fa_class', 'name', 'attack_stage', 'technique', 'threat'],
		filters: {
			attack_stage: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'elementary-actions/attack_stage',
					label: 'attackStage',
					multiple: true
				}
			}
		}
	},
	'operating-modes': {
		head: ['ref_id', 'name', 'likelihood'],
		body: ['ref_id', 'name', 'likelihood']
	},
	'kill-chains': {
		head: [
			'elementary_action',
			'attack_stage',
			'antecedents',
			'logic_operator',
			'supportingAssets'
		],
		body: ['elementary_action', 'attack_stage', 'antecedents', 'logic_operator', 'assets']
	},
	notifications: {
		head: ['read', 'category', 'title', 'created_at'],
		// Computed column: the API returns no `title`, NotificationTitle builds it from
		// `type` + `context`. tableSourceMapper keeps keys with no value, which is what
		// makes a computed column possible.
		body: ['is_read', 'category', 'title', 'created_at'],
		hasDescription: false,
		rowEmphasis: { field: 'is_read', equals: false },
		rowNavigation: {
			modelField: 'target_model',
			idField: 'object_id',
			markField: 'is_read',
			pathByType: { document_access_requested: '/portal-editor/requests' }
		},
		// `target_folder` is the target's domain, not this row's IAM scope: derived, so
		// it filters but never sorts -- a GenericForeignKey cannot be joined.
		optionalFields: {
			head: ['domain', 'readAt'],
			body: ['target_folder', 'read_at']
		},
		filters: {
			is_read: NOTIFICATION_READ_FILTER,
			category: NOTIFICATION_CATEGORY_FILTER,
			shared: NOTIFICATION_SHARED_FILTER,
			target_folder: DOMAIN_FILTER,
			created_at: CREATED_AT_FILTER,
			read_at: dateFilter('read_at', { isDateTime: true })
		}
	},
	'security-exceptions': {
		head: [
			'ref_id',
			'name',
			'severity',
			'status',
			'expiration_date',
			'domain',
			'associatedObjectsCount',
			'created_at'
		],
		body: [
			'ref_id',
			'name',
			'severity',
			'status',
			'expiration_date',
			'folder',
			'associated_objects_count',
			'created_at'
		],
		optionalFields: {
			head: ['updatedAt'],
			body: ['updated_at']
		},
		filters: {
			folder: DOMAIN_FILTER,
			severity: EXCEPTION_SEVERITY_FILTER,
			status: EXCEPTION_STATUS_FILTER,
			expiration_date: dateFilter('expiration_date'),
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER
		}
	},
	'findings-assessments': {
		head: [
			'ref_id',
			'name',
			'category',
			'evidences',
			'findings',
			'status',
			'treatmentProgress',
			'folder',
			'perimeter'
		],
		body: [
			'ref_id',
			'name',
			'category',
			'evidences',
			'findings_count',
			'status',
			'treatment_progress',
			'folder',
			'perimeter'
		],
		optionalFields: {
			head: ['authors', 'filteringLabels', 'reportedAt'],
			body: ['authors', 'filtering_labels', 'reported_at']
		},
		groupBy: ['folder', 'perimeter', 'category', 'status', 'authors', 'is_locked'],
		filters: {
			folder: DOMAIN_FILTER,
			perimeter: PERIMETER_FILTER,
			category: FINDINGS_ASSESSMENTS_CATEGORY_FILTER,
			status: FINDINGS_ASSESSMENTS_STATUS_FILTER,
			authors: AUTHOR_FILTER,
			filtering_labels: LABELS_FILTER,
			reported_at: dateFilter('reported_at')
		}
	},
	'posture-assessments': {
		head: ['ref_id', 'name', 'framework', 'assets', 'status', 'folder', 'perimeter'],
		body: ['ref_id', 'name', 'framework', 'assets', 'status', 'folder', 'perimeter'],
		filters: {
			folder: DOMAIN_FILTER,
			perimeter: PERIMETER_FILTER,
			framework: FRAMEWORK_FILTER,
			status: POSTURE_ASSESSMENT_STATUS_FILTER
		}
	},
	commitments: {
		head: ['target', 'state', 'committedDate', 'committedBy', 'domain'],
		body: ['target', 'state', 'committed_eta', 'committed_by', 'folder'],
		optionalFields: {
			head: ['commitmentNotes', 'createdAt', 'updatedAt'],
			body: ['notes', 'created_at', 'updated_at']
		},
		filters: {
			folder: DOMAIN_FILTER,
			state: COMMITMENT_STATE_FILTER,
			committed_by: COMMITMENT_OWNER_FILTER,
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER
		}
	},
	findings: {
		head: [
			'ref_id',
			'name',
			'domain',
			'findings_assessment',
			'severity',
			'owner',
			'status',
			'applied_controls',
			'taskTemplates',
			'labels'
		],
		body: [
			'ref_id',
			'name',
			'folder',
			'findings_assessment',
			'severity',
			'owner',
			'status',
			'applied_controls',
			'task_templates',
			'filtering_labels'
		],
		optionalFields: {
			head: ['description', 'priority', 'createdAt', 'updatedAt'],
			body: ['description', 'priority', 'created_at', 'updated_at']
		},
		groupBy: ['findings_assessment', 'folder', 'severity', 'status', 'priority', 'owner'],
		filters: {
			folder: DOMAIN_FILTER,
			findings_assessment: FINDINGS_BINDER_FILTER,
			inactive_assessment: INACTIVE_ASSESSMENT_FILTER,
			filtering_labels: LABELS_FILTER,
			severity: FINDINGS_SEVERITY_FILTER,
			status: FINDINGS_STATUS_FILTER,
			priority: FINDINGS_PRIORITY_FILTER,
			owner: FINDINGS_OWNER_FILTER,
			due_date: dateFilter('due_date'),
			eta: dateFilter('eta'),
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER
		}
	},
	incidents: {
		head: [
			'ref_id',
			'name',
			'status',
			'severity',
			'detection',
			'folder',
			'qualifications',
			'entities',
			'reportedAt',
			'updated_at'
		],
		body: [
			'ref_id',
			'name',
			'status',
			'severity',
			'detection',
			'folder',
			'qualifications',
			'entities',
			'reported_at',
			'updated_at'
		],
		optionalFields: {
			head: ['createdAt', 'labels'],
			body: ['created_at', 'filtering_labels']
		},
		filters: {
			folder: DOMAIN_FILTER,
			qualifications: QUALIFICATION_FILTER,
			entities: ENTITY_FILTER,
			status: INCIDENT_STATUS_FILTER,
			detection: INCIDENT_DETECTION_FILTER,
			severity: INCIDENT_SEVERITY_FILTER,
			filtering_labels: LABELS_FILTER,
			reported_at: dateFilter('reported_at', { isDateTime: true }),
			nis2_overdue: NIS2_OVERDUE_FILTER,
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER
		}
	},
	'timeline-entries': {
		head: ['entry_type', 'entry', 'author', 'created_at', 'updated_at', 'timestamp'],
		body: ['entry_type', 'entry', 'author', 'created_at', 'updated_at', 'timestamp']
	},
	campaigns: {
		head: ['name', 'kind', 'frameworks', 'status'],
		body: ['name', 'kind', 'frameworks', 'status'],
		filters: {
			kind: CAMPAIGN_KIND_FILTER,
			status: CAMPAIGN_STATUS_FILTER,
			frameworks: FRAMEWORK_FILTER
		}
	},
	'organisation-objectives': {
		head: [
			'refId',
			'name',
			'domain',
			'status',
			'health',
			'isActive',
			'startDate',
			'eta',
			'dueDate',
			'closingDate',
			'assignee'
		],
		body: [
			'ref_id',
			'name',
			'folder',
			'status',
			'health',
			'is_active',
			'start_date',
			'eta',
			'due_date',
			'closing_date',
			'assigned_to'
		],
		filters: {
			folder: DOMAIN_FILTER,
			status: ORGANISATION_OBJECTIVE_STATUS_FILTER,
			health: ORGANISATION_OBJECTIVE_HEALTH_FILTER,
			is_active: USER_IS_ACTIVE_FILTER,
			start_date: dateFilter('start_date'),
			eta: dateFilter('eta'),
			due_date: dateFilter('due_date'),
			closing_date: dateFilter('closing_date')
		}
	},
	'organisation-issues': {
		head: [
			'refId',
			'name',
			'category',
			'origin',
			'status',
			'startDate',
			'expirationDate',
			'domain'
		],
		body: [
			'ref_id',
			'name',
			'category',
			'origin',
			'status',
			'start_date',
			'expiration_date',
			'folder'
		],
		filters: {
			folder: DOMAIN_FILTER,
			category: ORGANISATION_ISSUE_CATEGORY_FILTER,
			origin: ORGANISATION_ISSUE_ORIGIN_FILTER,
			status: ORGANISATION_ISSUE_STATUS_FILTER,
			start_date: dateFilter('start_date'),
			expiration_date: dateFilter('expiration_date')
		}
	},
	'quantitative-risk-studies': {
		head: ['refId', 'name', 'description', 'status', 'updatedAt', 'domain'],
		body: ['ref_id', 'name', 'description', 'status', 'updated_at', 'folder'],
		optionalFields: {
			head: ['filteringLabels'],
			body: ['filtering_labels']
		},
		filters: {
			folder: DOMAIN_FILTER,
			status: RISK_ASSESSMENT_STATUS_FILTER,
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER,
			filtering_labels: LABELS_FILTER
		}
	},
	'quantitative-risk-scenarios': {
		head: [
			'isSelected',
			'ref_id',
			'name',
			'quantitativeRiskStudy',
			'assets',
			'threats',
			'qualifications',
			'currentAleDisplay',
			'residualAleDisplay',
			'status'
		],
		body: [
			'is_selected',
			'ref_id',
			'name',
			'quantitative_risk_study',
			'assets',
			'threats',
			'qualifications',
			'current_ale_display',
			'residual_ale_display',
			'status'
		],
		filters: {
			status: QUANT_RISK_SCENARIO_STATUS_FILTER,
			assets: ASSET_FILTER,
			threats: THREAT_FILTER,
			is_selected: IS_SELECTED_FILTER
		}
	},
	'quantitative-risk-hypotheses': {
		head: [
			'ref_id',
			'name',
			'riskStage',
			'simulationParameters',
			'lecChart',
			'ale',
			'addedAppliedControls',
			'treatmentCost',
			'rocDisplay',
			'isSelected'
		],
		body: [
			'ref_id',
			'name',
			'risk_stage',
			'simulation_parameters_display',
			'lec_data',
			'ale_display',
			'added_applied_controls',
			'treatment_cost_display',
			'roc_display',
			'is_selected'
		],
		filters: {
			is_selected: {
				component: AutocompleteSelect,
				props: {
					label: 'is_selected',
					options: YES_NO_OPTIONS,
					multiple: false
				}
			},
			risk_stage: RISK_STAGE_FILTER
		}
	},
	'task-templates': {
		head: [
			'refId',
			'name',
			'is_recurrent',
			'frequency',
			'assigned_to',
			'startDate',
			'lastOccurrenceStatus',
			'nextOccurrence',
			'nextOccurrenceStatus',
			'folder',
			'labels'
		],
		body: [
			'ref_id',
			'name',
			'is_recurrent',
			'schedule',
			'assigned_to',
			'task_date',
			'last_occurrence_status',
			'next_occurrence',
			'next_occurrence_status',
			'folder',
			'filtering_labels'
		],
		optionalFields: {
			head: ['appliedControls', 'enabled', 'createdAt', 'updatedAt'],
			body: ['applied_controls', 'enabled', 'created_at', 'updated_at']
		},
		filters: {
			folder: DOMAIN_FILTER,
			assigned_to: TASK_TEMPLATE_ASSIGNED_TO_FILTER,
			is_recurrent: IS_RECURRENT_FILTER,
			enabled: ENABLED_FILTER,
			last_occurrence_status: LAST_OCCURENCE_STATUS_FILTER,
			next_occurrence_status: NEXT_OCCURENCE_STATUS_FILTER,
			overdue: TASK_OVERDUE_FILTER,
			filtering_labels: LABELS_FILTER,
			task_date: dateFilter('task_date', { label: 'startDate' }),
			created_at: CREATED_AT_FILTER,
			updated_at: UPDATED_AT_FILTER
		}
	},
	'task-nodes': {
		head: ['due_date', 'status'],
		body: ['due_date', 'status'],
		filters: {
			status: TASK_STATUS_FILTER,
			past: PAST_FILTER,
			// URL-driven only (the "All occurrences" link on a task's detail page):
			// without an entry here the table drops the param instead of applying it.
			task_template: { hide: true } as ListViewFilterConfig,
			due_date: dateFilter('due_date')
		}
	},
	qualifications: {
		head: ['name', 'abbreviation'],
		body: ['name', 'abbreviation']
	},
	'custom-fields': {
		head: ['model', 'key', 'label', 'fieldType', 'required', 'domain'],
		body: ['model_label', 'key', 'label', 'field_type', 'required', 'folder'],
		filters: {
			folder: DOMAIN_FILTER
		}
	},
	terminologies: {
		head: ['field_path', 'name', 'description', 'translations', 'is_visible'],
		body: ['field_path', 'translated_name', 'description', 'translations', 'is_visible'],
		filters: {
			field_path: FIELD_PATH_FILTER,
			builtin: BUILTIN_FILTER,
			is_visible: IS_VISIBLE_FILTER
		}
	},
	'object-classifications': {
		head: ['name', 'description', 'ref_id', 'is_visible'],
		body: ['name', 'description', 'ref_id', 'is_visible'],
		filters: {
			builtin: BUILTIN_FILTER,
			is_visible: IS_VISIBLE_FILTER
		}
	},
	'classification-levels': {
		head: ['rank', 'abbreviation', 'name', 'hexcolor', 'is_visible'],
		body: ['rank', 'abbreviation', 'name', 'hexcolor', 'is_visible'],
		filters: {
			builtin: BUILTIN_FILTER,
			is_visible: IS_VISIBLE_FILTER
		}
	},
	'generic-collections': {
		head: ['ref_id', 'name', 'description', 'project', 'labels', 'folder'],
		body: ['ref_id', 'name', 'description', 'projects', 'filtering_labels', 'folder'],
		filters: {
			folder: DOMAIN_FILTER,
			filtering_labels: LABELS_FILTER
		}
	},
	accreditations: {
		head: ['ref_id', 'name', 'category', 'status', 'authority', 'author', 'expiry_date', 'folder'],
		body: ['ref_id', 'name', 'category', 'status', 'authority', 'author', 'expiry_date', 'folder'],
		filters: {
			folder: DOMAIN_FILTER,
			status: ACCREDITATION_STATUS_FILTER,
			category: ACCREDITATION_CATEGORY_FILTER,
			authority: ACCREDITATION_AUTHORITY_FILTER,
			filtering_labels: LABELS_FILTER,
			expiry_date: dateFilter('expiry_date')
		}
	},
	projects: {
		head: [
			'kind',
			'ref_id',
			'name',
			'status',
			'health',
			'securityTier',
			'securityPath',
			'owner',
			'progress',
			'folder'
		],
		body: [
			'kind',
			'ref_id',
			'name',
			'status',
			'health',
			'main_asset',
			'security_path',
			'owner',
			'progress',
			'folder'
		],
		optionalFields: {
			head: ['signOff', 'mainAsset', 'lifecycleStage'],
			body: ['sign_off', 'main_asset_name', 'main_asset_lifecycle']
		},
		filters: {
			folder: DOMAIN_FILTER,
			kind: PROJECT_KIND_FILTER,
			status: PROJECT_STATUS_FILTER,
			health: PROJECT_HEALTH_FILTER,
			main_asset__security_tier: ASSET_SECURITY_TIER_FILTER,
			security_status: PROJECT_SECURITY_STATUS_FILTER,
			filtering_labels: LABELS_FILTER
		}
	},
	'responsibility-matrices': {
		head: ['ref_id', 'name', 'preset', 'activities_count', 'folder'],
		body: ['ref_id', 'name', 'preset', 'activities_count', 'folder'],
		filters: {
			folder: DOMAIN_FILTER,
			filtering_labels: LABELS_FILTER
		}
	},
	'responsibility-roles': {
		head: ['code', 'name', 'taxonomy', 'color', 'order', 'builtin'],
		body: ['code', 'name', 'taxonomy', 'color', 'order', 'builtin'],
		filters: {}
	},
	'responsibility-matrix-activities': {
		head: ['name', 'description', 'order', 'matrix'],
		body: ['name', 'description', 'order', 'matrix'],
		filters: {}
	},
	'responsibility-assignments': {
		head: ['activity', 'actor', 'role'],
		body: ['activity', 'actor', 'role'],
		filters: {}
	},
	workflows: {
		head: ['name', 'description', 'triggerTypes', 'isActive', 'folder'],
		body: ['name', 'description', 'trigger_types', 'is_active', 'folder'],
		filters: {
			folder: DOMAIN_FILTER,
			filtering_labels: LABELS_FILTER,
			trigger_type: {
				component: AutocompleteSelect,
				props: {
					label: 'triggerType',
					options: TRIGGER_TYPE_OPTIONS,
					multiple: true
				}
			},
			is_active: {
				component: AutocompleteSelect,
				props: {
					label: 'isActive',
					options: YES_NO_OPTIONS,
					multiple: false
				}
			}
		}
	},
	'metric-definitions': {
		head: [
			'ref_id',
			'name',
			'description',
			'category',
			'unit',
			'tracking',
			'provider',
			'labels',
			'folder'
		],
		body: [
			'ref_id',
			'name',
			'description',
			'category',
			'unit',
			'collection',
			'provider',
			'filtering_labels',
			'folder'
		],
		filters: {
			folder: DOMAIN_FILTER,
			category: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'metric-definitions/category',
					optionsLabelField: 'label',
					optionsValueField: 'value',
					label: 'category',
					browserCache: 'force-cache',
					multiple: true
				}
			},
			collection: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'metric-instances/collection',
					optionsLabelField: 'label',
					optionsValueField: 'value',
					label: 'tracking',
					browserCache: 'force-cache',
					multiple: true
				}
			},
			library: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'loaded-libraries',
					label: 'library',
					multiple: true
				}
			},
			provider: {
				...PROVIDER_FILTER,
				props: {
					...PROVIDER_FILTER.props,
					optionsEndpoint: 'metric-definitions/provider'
				}
			},
			filtering_labels: LABELS_FILTER
		}
	},
	'metric-instances': {
		head: [
			'ref_id',
			'name',
			'metric_definition',
			'currentValue',
			'target_value',
			'status',
			'tracking',
			'lastRefresh',
			'folder'
		],
		body: [
			'ref_id',
			'name',
			'metric_definition',
			'current_value',
			'target_value',
			'status',
			'collection',
			'last_refresh',
			'folder'
		],
		optionalFields: {
			head: ['collectionFrequency'],
			body: ['collection_frequency']
		},
		filters: {
			folder: DOMAIN_FILTER,
			metric_definition: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'metric-definitions',
					label: 'metricDefinition',
					multiple: true
				}
			},
			status: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'metric-instances/status',
					optionsLabelField: 'label',
					optionsValueField: 'value',
					label: 'status',
					browserCache: 'force-cache',
					multiple: true
				}
			},
			collection: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'metric-instances/collection',
					optionsLabelField: 'label',
					optionsValueField: 'value',
					label: 'tracking',
					browserCache: 'force-cache',
					multiple: true
				}
			},
			owner: {
				component: AutocompleteSelect,
				props: {
					lazy: true,
					optionsEndpoint: ACTOR_FILTER_ENDPOINT,
					optionsLabelField: 'str',
					label: 'owner',
					multiple: true
				}
			},
			filtering_labels: LABELS_FILTER
		}
	},
	'custom-metric-samples': {
		head: ['metric_instance', 'timestamp', 'display_value'],
		body: ['metric_instance', 'timestamp', 'display_value']
	},
	dashboards: {
		head: ['ref_id', 'name', 'description', 'widget_count', 'labels', 'folder'],
		body: ['ref_id', 'name', 'description', 'widget_count', 'filtering_labels', 'folder'],
		filters: {
			folder: DOMAIN_FILTER,
			filtering_labels: LABELS_FILTER
		}
	},
	'dashboard-widgets': {
		head: [
			'display_title',
			'metric_instance',
			'chart_type_display',
			'time_range_display',
			'dashboard'
		],
		body: [
			'display_title',
			'metric_instance',
			'chart_type_display',
			'time_range_display',
			'dashboard'
		],
		filters: {
			folder: DOMAIN_FILTER,
			dashboard: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'metrology/dashboards',
					label: 'dashboard',
					multiple: true
				}
			},
			metric_instance: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'metrology/metric-instances',
					label: 'metricInstance',
					multiple: true
				}
			},
			chart_type: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'metrology/dashboard-widgets/chart_type',
					optionsLabelField: 'label',
					optionsValueField: 'value',
					label: 'chartType',
					browserCache: 'force-cache',
					multiple: true
				}
			}
		}
	},
	'dashboard-text-widgets': {
		head: ['display_title', 'dashboard'],
		body: ['display_title', 'dashboard'],
		filters: {
			folder: DOMAIN_FILTER,
			dashboard: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'metrology/dashboards',
					label: 'dashboard',
					multiple: true
				}
			}
		}
	},
	'dashboard-builtin-widgets': {
		head: ['display_title', 'dashboard'],
		body: ['display_title', 'dashboard'],
		filters: {
			folder: DOMAIN_FILTER,
			dashboard: {
				component: AutocompleteSelect,
				props: {
					optionsEndpoint: 'metrology/dashboards',
					label: 'dashboard',
					multiple: true
				}
			}
		}
	},
	actors: {
		head: ['name', 'type'],
		body: ['specific', 'type'],
		filters: {
			type: ACTOR_TYPE_FILTER
		}
	},
	extra: {
		filters: {
			risk: undefined,
			probability: undefined,
			impact: undefined,
			likelihood: undefined,
			gravity: undefined
		},
		body: ['users']
	},
	journeys: {
		head: ['name', 'project', 'preset', 'folder', 'appliedVersion', 'appliedAt', 'appliedBy'],
		body: ['name', 'project', 'preset', 'folder', 'applied_version', 'applied_at', 'applied_by'],
		filters: {
			folder: DOMAIN_FILTER
		}
	}
} as const satisfies ListViewFieldsConfig;

export type FilterKeys = {
	[K in keyof typeof listViewFields]: (typeof listViewFields)[K] extends { filters: infer F }
		? keyof F
		: never;
}[keyof typeof listViewFields];

export const contextMenuActions = {
	// One click to flip read/unread: a submenu is an extra step for two values.
	notifications: [
		{
			component: ToggleBooleanField,
			props: {
				field: 'is_read',
				labelWhenTrue: 'markAsUnread',
				labelWhenFalse: 'markAsRead',
				iconWhenTrue: 'fa-solid fa-envelope',
				iconWhenFalse: 'fa-solid fa-envelope-open'
			}
		}
	],
	findings: [
		{ component: ChangeChoiceField, props: { field: 'status', labelKey: 'changeStatus' } },
		{ component: ChangeChoiceField, props: { field: 'severity', labelKey: 'changeSeverity' } },
		{ component: ChangeChoiceField, props: { field: 'priority', labelKey: 'changePriority' } }
	],
	'applied-controls': [
		{ component: ChangeStatus, props: {} },
		{ component: ChangeImpact, props: {} },
		{ component: ChangeEffort, props: {} },
		{ component: ChangePriority, props: {} },
		{ component: ChangeCsfFunction, props: {} },
		{ component: ReplaceWith, props: {} }
	],
	evidences: [{ component: EvidenceChangeStatus, props: {} }],
	folders: [{ component: FolderToggleIamGroups, props: {} }],
	workflows: [{ component: WorkflowToggleActive, props: {} }],
	'task-nodes': [{ component: TaskNodeChangeStatus, props: {} }],
	'feared-events': [{ component: SelectObject, props: {} }],
	'ro-to': [{ component: SelectObject, props: {} }],
	stakeholders: [{ component: SelectObject, props: {} }],
	'attack-paths': [{ component: SelectObject, props: {} }],
	'operational-scenarios': [{ component: SelectObject, props: {} }],
	'elementary-actions': [{ component: ChangeAttackStage, props: {} }],
	vulnerabilities: [
		{ component: VulnerabilityChangeStatus, props: {} },
		{ component: VulnerabilityChangeSeverity, props: {} }
	],
	'asset-assessments': [{ component: ToggleRecoveryFlags, props: {} }],
	'metric-instances': [{ component: MetricInstanceEditValue, props: {} }],
	entities: [
		{ component: AssessTier, props: {} },
		{ component: ChangeTier, props: {} }
	],
	solutions: [
		{ component: AssessTier, props: {} },
		{ component: ChangeTier, props: {} }
	],
	assets: [{ component: AssessTier, props: {} }],
	processings: [
		{ component: ProcessingScreenDpia, props: {} },
		{ component: ProcessingChangeDpiaRequired, props: {} }
	]
};

// Batch action configuration.
//
// Two shapes, discriminated by `type`, matching two kinds of relationships:
// - Row operations (BatchActionConfig): act on the selected objects themselves.
//   Use these when the relationship is REIFIED — it has its own model,
//   permissions and data (e.g. AssetAssessment), so re-adding does NOT restore
//   what removing destroyed. Per-row child-model permissions, per-row results.
// - Parent mutations (ParentActionConfig): the selection only parameterizes an
//   edit of the PARENT object. Use these for ANONYMOUS links (e.g. group
//   membership, a bare M2M), where removal loses nothing but the link itself.
//   Authorized by `change` on the parent via the endpoint's
//   permission_overrides; single {count} response, no per-row results.
export interface BatchActionConfig {
	type:
		| 'delete'
		| 'change_field'
		| 'change_m2m'
		| 'add_m2m'
		| 'remove_m2m'
		| 'change_folder'
		| 'group'
		| 'merge'
		| 'compose';
	label: string;
	icon: string;
	field?: string;
	optionsEndpoint?: string;
	// A change_field value fixed by config ("mark as read") rather than picked by the
	// user. Mutually exclusive with optionsEndpoint: skips the picker.
	value?: string;
	// Hidden from non-admins; the backend refuses them on its own (UX only).
	adminOnly?: boolean;
	enableDoubleDash?: boolean;
	multiSelect?: boolean;
	inputType?: 'date' | 'text';
	children?: BatchActionConfig[];
	minSelection?: number;
	maxSelection?: number;
	confirmMessage?: string; // i18n key for an extra confirm warning, receives {count}
	/** A change_field on `parent_folder` of domains: picked from the domain tree with
	 * the selection's subtrees pruned, after a preview of what the domains carry along. */
	moveFolders?: boolean;
}

export interface ParentActionConfig {
	type: 'parent_action';
	action: string; // parent action url segment, e.g. 'remove-members'
	payloadField: string; // request body key holding the selected ids, e.g. 'users'
	label: string; // i18n key for the button
	icon?: string;
	confirmMessage?: string; // i18n key for the confirm body, receives {count} (defaults to 'confirmRemoveSelected')
	successMessage?: string; // i18n key for the success toast (defaults to 'saved')
	// Resolved at runtime by the embedding view (parent url + id + action);
	// never set in static config.
	endpoint?: string;
}

export type TableBatchAction = BatchActionConfig | ParentActionConfig;

const LABELS_BATCH_ACTION: BatchActionConfig = {
	type: 'group',
	label: 'manageLabels',
	icon: 'fa-solid fa-tags',
	children: [
		{
			type: 'add_m2m',
			label: 'addLabels',
			icon: 'fa-solid fa-plus',
			field: 'filtering_labels',
			optionsEndpoint: 'filtering-labels',
			multiSelect: true
		},
		{
			type: 'remove_m2m',
			label: 'removeLabels',
			icon: 'fa-solid fa-minus',
			field: 'filtering_labels',
			optionsEndpoint: 'filtering-labels',
			multiSelect: true
		}
	]
};

export const quickFilterPresets: Partial<
	Record<urlModel, { label: string; icon: string; field: string; values: string[] }[]>
> = {
	processings: [
		{
			label: 'controllerRegister',
			icon: 'fa-clipboard-list',
			field: 'role',
			values: ['privacy_controller', 'privacy_joint_controller']
		},
		{
			label: 'processorRegister',
			icon: 'fa-handshake',
			field: 'role',
			values: ['privacy_data_processor']
		}
	]
};

export const batchActions: Partial<Record<urlModel, BatchActionConfig[]>> = {
	// Only the MCP and PAT flags: UserWriteSerializer keeps them admin-only, and
	// turning one off revokes the users' app connections or personal access tokens
	// (iam/models.py _revoke_lost_app_access).
	users: [
		{
			type: 'change_field',
			label: 'allowAppConnections',
			icon: 'fa-solid fa-plug-circle-check',
			field: 'can_connect_apps',
			value: 'true',
			adminOnly: true
		},
		{
			type: 'change_field',
			label: 'blockAppConnections',
			icon: 'fa-solid fa-plug-circle-xmark',
			field: 'can_connect_apps',
			value: 'false',
			adminOnly: true,
			confirmMessage: 'blockAppConnectionsConfirm'
		},
		{
			type: 'change_field',
			label: 'allowPersonalAccessTokens',
			icon: 'fa-solid fa-key',
			field: 'can_use_pat',
			value: 'true',
			adminOnly: true
		},
		{
			type: 'change_field',
			label: 'blockPersonalAccessTokens',
			icon: 'fa-solid fa-ban',
			field: 'can_use_pat',
			value: 'false',
			adminOnly: true,
			confirmMessage: 'blockPersonalAccessTokensConfirm'
		}
	],
	// The whole vocabulary: read stops the reminder, delete removes the message (§4).
	notifications: [
		{
			type: 'change_field',
			label: 'markAsRead',
			icon: 'fa-solid fa-envelope-open',
			field: 'is_read',
			value: 'true'
		},
		{
			type: 'change_field',
			label: 'markAsUnread',
			icon: 'fa-solid fa-envelope',
			field: 'is_read',
			value: 'false'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	'document-templates': [{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }],
	'document-containers': [
		{
			type: 'group',
			label: 'changeAttributes',
			icon: 'fa-solid fa-sliders',
			children: [
				{
					type: 'change_field',
					label: 'changeDocumentType',
					icon: 'fa-solid fa-file-lines',
					field: 'document_type',
					optionsEndpoint: 'document-containers/document_type'
				},
				{
					type: 'change_field',
					label: 'changeClassification',
					icon: 'fa-solid fa-lock',
					field: 'classification',
					optionsEndpoint: 'classification-levels',
					enableDoubleDash: true
				}
			]
		},
		LABELS_BATCH_ACTION,
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	'filtering-labels': [
		{
			type: 'merge',
			label: 'mergeLabels',
			icon: 'fa-solid fa-code-merge',
			minSelection: 2,
			maxSelection: 20
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	'asset-assessments': [
		{
			type: 'delete',
			label: 'delete',
			icon: 'fa-solid fa-trash',
			// Removing an asset from a BIA deletes its assessment — a reified
			// association — so the confirm must disclose the cascade.
			confirmMessage: 'confirmRemoveAssetAssessments'
		}
	],
	'applied-controls': [
		{
			type: 'change_field',
			label: 'commitment',
			icon: 'fa-solid fa-handshake',
			field: 'commitment_state',
			optionsEndpoint: 'applied-controls/commitment_state'
		},
		{
			type: 'group',
			label: 'changeAttributes',
			icon: 'fa-solid fa-sliders',
			children: [
				{
					type: 'change_field',
					label: 'changeStatus',
					icon: 'fa-solid fa-arrow-right-arrow-left',
					field: 'status',
					optionsEndpoint: 'applied-controls/status'
				},
				{
					type: 'change_field',
					label: 'batchChangePriority',
					icon: 'fa-solid fa-arrow-up-wide-short',
					field: 'priority',
					optionsEndpoint: 'applied-controls/priority',
					enableDoubleDash: true
				},
				{
					type: 'change_field',
					label: 'changeEta',
					icon: 'fa-solid fa-calendar-day',
					field: 'eta',
					inputType: 'date'
				},
				{
					type: 'change_field',
					label: 'changeCsfFunction',
					icon: 'fa-solid fa-shield-halved',
					field: 'csf_function',
					optionsEndpoint: 'applied-controls/csf_function',
					enableDoubleDash: true
				}
			]
		},
		{
			type: 'change_m2m',
			label: 'changeOwner',
			icon: 'fa-solid fa-user-pen',
			field: 'owner',
			optionsEndpoint: 'actors',
			multiSelect: true
		},
		LABELS_BATCH_ACTION,
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{
			type: 'merge',
			label: 'mergeControls',
			icon: 'fa-solid fa-code-merge',
			minSelection: 2,
			maxSelection: 20
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	policies: [
		{
			type: 'change_field',
			label: 'changeStatus',
			icon: 'fa-solid fa-arrow-right-arrow-left',
			field: 'status',
			optionsEndpoint: 'policies/status'
		},
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{
			type: 'merge',
			label: 'mergeControls',
			icon: 'fa-solid fa-code-merge',
			minSelection: 2,
			maxSelection: 20
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	evidences: [
		{
			type: 'change_field',
			label: 'changeStatus',
			icon: 'fa-solid fa-arrow-right-arrow-left',
			field: 'status',
			optionsEndpoint: 'evidences/status'
		},
		{
			type: 'change_m2m',
			label: 'changeOwner',
			icon: 'fa-solid fa-user-pen',
			field: 'owner',
			optionsEndpoint: 'actors',
			multiSelect: true
		},
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	incidents: [
		{
			type: 'change_field',
			label: 'changeStatus',
			icon: 'fa-solid fa-arrow-right-arrow-left',
			field: 'status',
			optionsEndpoint: 'incidents/status'
		},
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	'risk-scenarios': [
		{
			type: 'change_field',
			label: 'changeTreatment',
			icon: 'fa-solid fa-shield-halved',
			field: 'treatment',
			optionsEndpoint: 'risk-scenarios/treatment'
		},
		{
			type: 'change_m2m',
			label: 'changeOwner',
			icon: 'fa-solid fa-user-pen',
			field: 'owner',
			optionsEndpoint: 'actors',
			multiSelect: true
		},
		LABELS_BATCH_ACTION,
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	'risk-assessments': [
		{
			type: 'change_field',
			label: 'changeStatus',
			icon: 'fa-solid fa-arrow-right-arrow-left',
			field: 'status',
			optionsEndpoint: 'risk-assessments/status'
		},
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	'compliance-assessments': [
		{
			type: 'change_field',
			label: 'changeStatus',
			icon: 'fa-solid fa-arrow-right-arrow-left',
			field: 'status',
			optionsEndpoint: 'compliance-assessments/status'
		},
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	'business-impact-analysis': [
		{
			type: 'change_field',
			label: 'changeStatus',
			icon: 'fa-solid fa-arrow-right-arrow-left',
			field: 'status',
			optionsEndpoint: 'business-impact-analysis/status'
		},
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	findings: [
		{
			type: 'change_field',
			label: 'changeStatus',
			icon: 'fa-solid fa-arrow-right-arrow-left',
			field: 'status',
			optionsEndpoint: 'findings/status'
		},
		{
			type: 'change_field',
			label: 'batchChangeFindingsAssessment',
			icon: 'fa-solid fa-folder-tree',
			field: 'findings_assessment',
			optionsEndpoint: 'findings-assessments',
			enableDoubleDash: true
		},
		{
			type: 'change_m2m',
			label: 'changeOwner',
			icon: 'fa-solid fa-user-pen',
			field: 'owner',
			optionsEndpoint: 'actors',
			multiSelect: true
		},
		LABELS_BATCH_ACTION,
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	'task-nodes': [
		{
			type: 'change_field',
			label: 'changeStatus',
			icon: 'fa-solid fa-arrow-right-arrow-left',
			field: 'status',
			optionsEndpoint: 'task-nodes/status'
		}
	],
	'requirement-assessments': [
		{
			type: 'change_field',
			label: 'changeResult',
			icon: 'fa-solid fa-clipboard-check',
			field: 'result',
			optionsEndpoint: 'requirement-assessments/result'
		}
	],
	'organisation-objectives': [
		{
			type: 'change_field',
			label: 'changeStatus',
			icon: 'fa-solid fa-arrow-right-arrow-left',
			field: 'status',
			optionsEndpoint: 'organisation-objectives/status'
		},
		{
			type: 'change_field',
			label: 'changeHealth',
			icon: 'fa-solid fa-heart-pulse',
			field: 'health',
			optionsEndpoint: 'organisation-objectives/health'
		},
		{
			type: 'change_field',
			label: 'changeIsActive',
			icon: 'fa-solid fa-toggle-on',
			field: 'is_active',
			optionsEndpoint: 'organisation-objectives/is_active'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	'task-templates': [
		{
			type: 'change_field',
			label: 'commitment',
			icon: 'fa-solid fa-handshake',
			field: 'commitment_state',
			optionsEndpoint: 'applied-controls/commitment_state'
		},
		{
			type: 'change_m2m',
			label: 'changeAssignee',
			icon: 'fa-solid fa-user-pen',
			field: 'assigned_to',
			optionsEndpoint: 'actors',
			multiSelect: true
		},
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	assets: [
		{
			type: 'change_field',
			label: 'changeLifecycleStage',
			icon: 'fa-solid fa-arrows-rotate',
			field: 'lifecycle_stage',
			optionsEndpoint: 'terminologies?field_path=asset.lifecycle_stage&is_visible=true',
			enableDoubleDash: true
		},
		{
			type: 'change_m2m',
			label: 'changeOwner',
			icon: 'fa-solid fa-user-pen',
			field: 'owner',
			optionsEndpoint: 'actors',
			multiSelect: true
		},
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		LABELS_BATCH_ACTION,
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	'security-exceptions': [
		{
			type: 'change_field',
			label: 'changeStatus',
			icon: 'fa-solid fa-arrow-right-arrow-left',
			field: 'status',
			optionsEndpoint: 'security-exceptions/status'
		},
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	vulnerabilities: [
		{
			type: 'change_field',
			label: 'changeStatus',
			icon: 'fa-solid fa-arrow-right-arrow-left',
			field: 'status',
			optionsEndpoint: 'vulnerabilities/status'
		},
		{
			type: 'change_field',
			label: 'batchChangeSeverity',
			icon: 'fa-solid fa-arrow-up-wide-short',
			field: 'severity',
			optionsEndpoint: 'vulnerabilities/severity'
		},
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	'security-advisories': [
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	cwes: [
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	campaigns: [
		{
			type: 'change_field',
			label: 'changeStatus',
			icon: 'fa-solid fa-arrow-right-arrow-left',
			field: 'status',
			optionsEndpoint: 'campaigns/status'
		},
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	contracts: [
		{
			type: 'change_field',
			label: 'changeStatus',
			icon: 'fa-solid fa-arrow-right-arrow-left',
			field: 'status',
			optionsEndpoint: 'contracts/status'
		},
		{
			type: 'change_m2m',
			label: 'changeOwner',
			icon: 'fa-solid fa-user-pen',
			field: 'owner',
			optionsEndpoint: 'actors',
			multiSelect: true
		},
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	'organisation-issues': [
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	'validation-flows': [{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }],
	'quantitative-risk-studies': [{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }],
	'ebios-rm': [
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	entities: [
		{
			type: 'change_field',
			label: 'changeTier',
			icon: 'fa-solid fa-layer-group',
			field: 'tier',
			optionsEndpoint: 'tiers?is_visible=true'
		},
		{
			type: 'change_field',
			label: 'changeIsActive',
			icon: 'fa-solid fa-toggle-on',
			field: 'is_active',
			optionsEndpoint: 'entities/is_active'
		},
		LABELS_BATCH_ACTION,
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	representatives: [{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }],
	solutions: [
		{
			type: 'change_field',
			label: 'changeTier',
			icon: 'fa-solid fa-layer-group',
			field: 'tier',
			optionsEndpoint: 'tiers?is_visible=true'
		},
		{
			type: 'change_field',
			label: 'changeIsActive',
			icon: 'fa-solid fa-toggle-on',
			field: 'is_active',
			optionsEndpoint: 'solutions/is_active'
		},
		LABELS_BATCH_ACTION,
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	'entity-assessments': [
		{
			type: 'change_field',
			label: 'changeStatus',
			icon: 'fa-solid fa-arrow-right-arrow-left',
			field: 'status',
			optionsEndpoint: 'entity-assessments/status'
		},
		{
			type: 'change_field',
			label: 'changeConclusion',
			icon: 'fa-solid fa-flag-checkered',
			field: 'conclusion',
			optionsEndpoint: 'entity-assessments/conclusion'
		},
		LABELS_BATCH_ACTION,
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	'data-transfers': [
		{
			type: 'change_field',
			label: 'changeTransferMechanism',
			icon: 'fa-solid fa-right-left',
			field: 'transfer_mechanism',
			optionsEndpoint: 'data-transfers/transfer_mechanism'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	'personal-data': [
		{
			type: 'change_field',
			label: 'changeDeletionPolicy',
			icon: 'fa-solid fa-clock-rotate-left',
			field: 'deletion_policy',
			optionsEndpoint: 'personal-data/deletion_policy'
		},
		{
			type: 'change_field',
			label: 'changeIsSensitive',
			icon: 'fa-solid fa-shield-halved',
			field: 'is_sensitive',
			optionsEndpoint: 'personal-data/is_sensitive'
		},
		{
			type: 'change_field',
			label: 'changeRetention',
			icon: 'fa-solid fa-hourglass-half',
			field: 'retention',
			inputType: 'text'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	processings: [
		{
			type: 'change_field',
			label: 'changeStatus',
			icon: 'fa-solid fa-arrow-right-arrow-left',
			field: 'status',
			optionsEndpoint: 'processings/status'
		},
		{
			type: 'change_field',
			label: 'setDpiaRequirementManually',
			icon: 'fa-solid fa-scale-balanced',
			field: 'dpia_required',
			optionsEndpoint: 'processings/dpia_required'
		},
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	'findings-assessments': [
		{
			type: 'change_field',
			label: 'changeStatus',
			icon: 'fa-solid fa-arrow-right-arrow-left',
			field: 'status',
			optionsEndpoint: 'findings-assessments/status'
		},
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	],
	folders: folderBatchActions,
	'metric-instances': [
		{
			type: 'compose',
			label: 'computeFromSelection',
			icon: 'fa-solid fa-calculator',
			maxSelection: 20
		},
		{
			type: 'change_field',
			label: 'changeStatus',
			icon: 'fa-solid fa-arrow-right-arrow-left',
			field: 'status',
			optionsEndpoint: 'metric-instances/status'
		},
		{
			type: 'change_folder',
			label: 'changeDomain',
			icon: 'fa-solid fa-folder',
			optionsEndpoint: 'folders?content_type=DO&content_type=GL'
		},
		{ type: 'delete', label: 'delete', icon: 'fa-solid fa-trash' }
	]
};

export function getBatchActions(
	model: urlModel,
	featureFlags: Record<string, boolean> = {}
): BatchActionConfig[] {
	const flaggedFields = getModelInfo(model)?.flaggedFields;
	const enabled = (action: BatchActionConfig): boolean => {
		const flag = action.field ? flaggedFields?.[action.field] : undefined;
		if (!isFieldFlagEnabled(flag, featureFlags)) return false;
		return action.type !== 'group' || (action.children ?? []).some(enabled);
	};
	return (batchActions[model] ?? []).filter(enabled);
}

export function getListViewFields({
	key,
	featureFlags = {},
	includeOptional = false
}: {
	key: string;
	featureFlags: Record<string, boolean>;
	includeOptional?: boolean;
}) {
	if (!Object.keys(listViewFields).includes(key)) {
		return { head: [], body: [] };
	}

	const baseEntry = listViewFields[key];
	const model = getModelInfo(key);

	let head = [...baseEntry.head];
	let body = [...baseEntry.body];

	// Optional fields are appended after the defaults but are hidden by default in the UI.
	if (includeOptional && baseEntry.optionalFields) {
		head = [...head, ...baseEntry.optionalFields.head];
		body = [...body, ...baseEntry.optionalFields.body];
	}

	// Applied after the optional columns are in place: a flagged field offered only
	// as an opt-in column must disappear with its flag too.
	if (model?.flaggedFields) {
		const indicesToPop = body
			.map((field: string, index: number) => {
				const flags = model.flaggedFields?.[field];
				if (!flags) return -1;
				return isFieldFlagEnabled(flags, featureFlags) ? -1 : index;
			})
			.filter((i) => i !== -1);

		head = head.filter((_, index) => !indicesToPop.includes(index));
		body = body.filter((_, index) => !indicesToPop.includes(index));
	}

	return {
		...baseEntry,
		head,
		body
	};
}

export const headData = (model: urlModel): Record<string, string> =>
	listViewFields[model].body.reduce(
		(obj, key, index) => {
			obj[key] = listViewFields[model].head[index];
			return obj;
		},
		{} as Record<string, string>
	);
