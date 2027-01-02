import { BASE_API_URL } from '#lib/utils/constants.js';
import type { PageServerLoad } from './$types';
import { m } from '#paraglide/messages.js';

function buildMultiParam(key: string, values: string[]): string {
	if (!values || values.length === 0) return '';
	return values.map((v) => `${key}=${v}`).join('&');
}

function buildEndpoint(base: string, filterParams: string, extraParams: string = ''): string {
	const params = [filterParams, extraParams].filter(Boolean).join('&');
	return params ? `${base}?${params}` : base;
}

export const load: PageServerLoad = async ({ fetch, parent, url }) => {
	const { user, featureflags } = await parent();
	const includeTeams = url.searchParams.get('include_teams') === 'true';
	const filterActorIds = url.searchParams.getAll('actor');

	let actorIds: string[] = [];
	let filterActorLabels: string[] = [];
	let approverUserIds: string[] = []; // User IDs for validation flows (approver is User FK, not Actor)
	let data: any;

	if (filterActorIds.length > 0) {
		// Filter by specific actors - fetch actor details for labels and user IDs
		actorIds = filterActorIds;
		// Fetch details for each actor
		await Promise.all(
			filterActorIds.map(async (actorId) => {
				try {
					const actorRes = await fetch(`${BASE_API_URL}/actors/${actorId}/`);
					if (actorRes.ok) {
						const actorData = await actorRes.json();
						filterActorLabels.push(actorData.str || actorData.name || actorId);

						// Extract user IDs for validation flows approver filter
						// Note: ActorReadSerializer returns 'specific' field (not 'user' or 'team')
						if (actorData.type === 'user' && actorData.specific?.id) {
							approverUserIds.push(actorData.specific.id);
						} else if (actorData.type === 'team' && actorData.specific?.id) {
							// For teams, fetch team members to get their user IDs
							try {
								const teamRes = await fetch(`${BASE_API_URL}/teams/${actorData.specific.id}/`);
								if (teamRes.ok) {
									const teamData = await teamRes.json();
									// Add leader, deputies, and members
									if (teamData.leader?.id) approverUserIds.push(teamData.leader.id);
									teamData.deputies?.forEach((d: { id: string }) => {
										if (d.id) approverUserIds.push(d.id);
									});
									teamData.members?.forEach((m: { id: string }) => {
										if (m.id) approverUserIds.push(m.id);
									});
								}
							} catch {
								// If team fetch fails, continue
							}
						}
					}
				} catch {
					// If actor fetch fails, use the ID as label
					filterActorLabels.push(actorId);
				}
			})
		);
		// Deduplicate user IDs
		approverUserIds = [...new Set(approverUserIds)];
		// Still fetch my_assignments for metrics display
		const res = await fetch(
			`${BASE_API_URL}/folders/my_assignments/?include_teams=${includeTeams}`
		);
		data = await res.json();
	} else {
		// Default: current user's assignments
		const res = await fetch(
			`${BASE_API_URL}/folders/my_assignments/?include_teams=${includeTeams}`
		);
		data = await res.json();
		// Actor IDs from backend ensure consistency with backend filtering
		actorIds = data.actor_ids || [];
		// For validation flows, use current user's ID
		approverUserIds = [user.id];
	}

	const ownerParams = buildMultiParam('owner', actorIds);
	const ownersParams = buildMultiParam('owners', actorIds);
	const authorsParams = buildMultiParam('authors', actorIds);
	const assignedToParams = buildMultiParam('assigned_to', actorIds);
	const approverParams = buildMultiParam('approver', approverUserIds);
	const reviewersParams = buildMultiParam('reviewers', actorIds);
	// Without a reviewer filter the endpoint would return every response in scope.
	const quickFormsEnabled = Boolean(featureflags?.quick_forms && reviewersParams);

	const countEndpoints: Record<string, string> = {
		appliedControls: buildEndpoint('/applied-controls', ownerParams, 'limit=1'),
		tasks: buildEndpoint('/task-templates', assignedToParams, 'limit=1'),
		complianceAssessments: buildEndpoint('/compliance-assessments', authorsParams, 'limit=1'),
		riskAssessments: buildEndpoint('/risk-assessments', authorsParams, 'limit=1'),
		riskScenarios: buildEndpoint('/risk-scenarios', ownerParams, 'limit=1'),
		incidents: buildEndpoint('/incidents', ownersParams, 'limit=1'),
		securityExceptions: buildEndpoint('/security-exceptions', ownersParams, 'limit=1'),
		findingsAssessments: buildEndpoint('/findings-assessments', authorsParams, 'limit=1'),
		findings: buildEndpoint('/findings', ownerParams, 'limit=1'),
		organisationObjectives: buildEndpoint('/organisation-objectives', assignedToParams, 'limit=1'),
		rightRequests: buildEndpoint('/privacy/right-requests', ownerParams, 'limit=1'),
		metricInstances: buildEndpoint('/metrology/metric-instances', ownerParams, 'limit=1')
	};

	// Fail closed: these sections are scoped to a resolved approver. Without an approver
	// filter the endpoints would return every item in scope instead of the approver's own.
	if (approverParams) {
		// Journey approvals can be asked for with the validations feature off: only what is
		// still waiting is listed then.
		countEndpoints.validationFlows = buildEndpoint(
			'/validation-flows',
			approverParams,
			featureflags?.validation_flows ? 'limit=1' : 'status=submitted&limit=1'
		);
		countEndpoints.riskAcceptances = buildEndpoint(
			'/risk-acceptances',
			approverParams,
			'state=submitted&limit=1'
		);
	}

	if (quickFormsEnabled) {
		countEndpoints.quickFormResponses = buildEndpoint(
			'/quick-form-responses',
			reviewersParams,
			'status=submitted&status=in_review&limit=1'
		);
	}

	const countsPromise = Promise.all(
		Object.entries(countEndpoints).map(async ([key, endpoint]) => {
			try {
				const countRes = await fetch(`${BASE_API_URL}${endpoint}`);
				const countData = await countRes.json();
				return [key, countData.count || 0] as const;
			} catch {
				return [key, 0] as const;
			}
		})
	).then((entries) => Object.fromEntries(entries) as Record<string, number>);

	return {
		data,
		user,
		includeTeams,
		quickFormsEnabled,
		actorIds,
		approverUserIds,
		filterActorIds,
		filterActorLabels,
		title: m.myAssignments(),
		stream: {
			counts: countsPromise
		}
	};
};
