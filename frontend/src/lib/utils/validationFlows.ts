import { safeTranslate } from '#lib/utils/i18n.js';
import { m } from '#paraglide/messages.js';

export type ValidationFlowAction =
	'approve' | 'reject' | 'request_changes' | 'drop' | 'revoke' | 'resubmit';

export interface ValidationStageInput {
	name: string;
	mode: 'any' | 'all';
	approvers: { user?: string | null; team?: string | null }[];
}

export const VALIDATION_FLOW_MODEL_URLS: Record<string, string> = {
	compliance_assessments: 'compliance-assessments',
	risk_assessments: 'risk-assessments',
	business_impact_analysis: 'business-impact-analysis',
	crq_studies: 'quantitative-risk-studies',
	ebios_studies: 'ebios-rm',
	entity_assessments: 'entity-assessments',
	findings_assessments: 'findings-assessments',
	evidences: 'evidences',
	security_exceptions: 'security-exceptions',
	policies: 'policies',
	processings: 'processings',
	accreditations: 'accreditations',
	contracts: 'contracts',
	requirement_assessments: 'requirement-assessments',
	risk_scenarios: 'risk-scenarios',
	applied_controls: 'applied-controls',
	assets: 'assets',
	findings: 'findings',
	vulnerabilities: 'vulnerabilities'
};

export function validationFlowModelLabels(): Record<string, string> {
	return {
		compliance_assessments: m.complianceAssessments(),
		risk_assessments: m.riskAssessments(),
		business_impact_analysis: m.businessImpactAnalysis(),
		crq_studies: m.quantitativeRiskStudies(),
		ebios_studies: m.ebiosRmStudies(),
		entity_assessments: m.entityAssessments(),
		findings_assessments: m.findingsAssessments(),
		evidences: m.evidences(),
		security_exceptions: m.securityExceptions(),
		policies: m.policies(),
		processings: m.processings(),
		accreditations: m.accreditations(),
		contracts: m.contracts(),
		requirement_assessments: m.requirementAssessments(),
		risk_scenarios: m.riskScenarios(),
		applied_controls: m.appliedControls(),
		assets: m.assets(),
		findings: m.findings(),
		vulnerabilities: m.vulnerabilities()
	};
}

export function validationFlowItemHref(key: string, item: any): string {
	return `/${VALIDATION_FLOW_MODEL_URLS[key]}/${item.id}`;
}

/**
 * Translated message out of a DRF error body ({error: "key"} or {field: ["key"]}) —
 * backend errors are camelCase i18n keys, optionally with extra context fields
 * (e.g. from_status/to_status on rejected transitions).
 */
export function validationFlowErrorMessage(body: any): string | undefined {
	if (typeof body === 'string') return safeTranslate(body);
	if (!body || typeof body !== 'object') return undefined;
	const leaf = (value: any) => (Array.isArray(value) ? value[0] : value);
	const key = leaf(Object.values(body)[0]);
	if (typeof key !== 'string') return undefined;
	if (key === 'validationStatusTransitionNotAllowed') {
		return m.validationStatusTransitionNotAllowed({
			fromStatus: safeTranslate(String(leaf(body.from_status) ?? '')),
			toStatus: safeTranslate(String(leaf(body.to_status) ?? ''))
		});
	}
	return safeTranslate(key);
}

/** Flattened view of everything a flow is about, across all its object types. */
export function validationFlowLinkedObjects(flow: any): { key: string; item: any; href: string }[] {
	const objects: { key: string; item: any; href: string }[] = [];
	for (const key of Object.keys(VALIDATION_FLOW_MODEL_URLS)) {
		const value = flow[key];
		if (!Array.isArray(value)) continue;
		for (const item of value) {
			objects.push({ key, item, href: validationFlowItemHref(key, item) });
		}
	}
	return objects;
}

export const VALIDATION_STATUS_COLORS: Record<string, string> = {
	submitted: 'bg-blue-100 text-blue-800',
	accepted: 'bg-green-100 text-green-800',
	approved: 'bg-green-100 text-green-800',
	rejected: 'bg-red-100 text-red-800',
	revoked: 'bg-surface-100-900 text-surface-950-50',
	expired: 'bg-orange-100 text-orange-800',
	dropped: 'bg-surface-100-900 text-surface-950-50',
	change_requested: 'bg-yellow-100 text-yellow-800'
};

export function validationStatusColor(status: string): string {
	return VALIDATION_STATUS_COLORS[status] ?? 'bg-surface-100-900 text-surface-950-50';
}

/** Sent with a decision, which is refused if the flow has moved on since. */
export function activeStageId(flow: any): string {
	return flow.stages?.find((stage: any) => stage.status === 'active')?.id ?? '';
}

/** Transitions the given user may trigger on a flow, mirroring the backend rules. */
export function validationFlowActions(flow: any, userId: string): ValidationFlowAction[] {
	const isRequester = String(userId) === String(flow.requester?.id);
	switch (flow.status) {
		case 'submitted':
			return [
				...(flow.can_decide ? (['approve', 'reject', 'request_changes'] as const) : []),
				// Dropping a workflow's request fails its run.
				...(isRequester || (flow.can_decide && flow.origin !== 'workflow')
					? (['drop'] as const)
					: [])
			];
		case 'accepted':
			return flow.can_revoke ? ['revoke'] : [];
		case 'change_requested':
			return isRequester && flow.origin !== 'workflow' ? ['resubmit', 'drop'] : [];
		default:
			return [];
	}
}

export const VALIDATION_ACTION_ICONS: Record<ValidationFlowAction, string> = {
	approve: 'fa-check',
	reject: 'fa-xmark',
	request_changes: 'fa-pencil',
	drop: 'fa-trash',
	revoke: 'fa-ban',
	resubmit: 'fa-paper-plane'
};

export const VALIDATION_ACTION_CLASSES: Record<ValidationFlowAction, string> = {
	approve: 'preset-filled-success-500',
	reject: 'preset-filled-error-500',
	request_changes: 'preset-tonal-warning',
	drop: 'preset-tonal-surface',
	revoke: 'preset-filled-warning-500',
	resubmit: 'preset-filled-primary-500'
};

export function validationActionLabels(): Record<ValidationFlowAction, string> {
	return {
		approve: m.approve(),
		reject: m.reject(),
		request_changes: m.requestChanges(),
		drop: m.drop(),
		revoke: m.revoke(),
		resubmit: m.resubmit()
	};
}
