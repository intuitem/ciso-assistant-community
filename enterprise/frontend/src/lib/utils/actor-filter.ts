import { BASE_API_URL } from '#lib/utils/constants.js';

interface ActorFilter {
	actorIds: string[];
	actorLabels: string[];
	/** User IDs for validation flows (approver is User FK, not Actor). */
	approverUserIds: string[];
}

/** The actors picked in "My assignments" (`?actor=...`), or `undefined` if there are none. */
export async function loadActorFilter({
	fetch,
	url
}: {
	fetch: typeof globalThis.fetch;
	url: URL;
}): Promise<ActorFilter | undefined> {
	const actorIds = url.searchParams.getAll('actor');
	if (actorIds.length === 0) return undefined;

	const actorLabels: string[] = [];
	const approverUserIds: string[] = [];

	await Promise.all(
		actorIds.map(async (actorId) => {
			try {
				const actorRes = await fetch(`${BASE_API_URL}/actors/${actorId}/`);
				if (actorRes.ok) {
					const actorData = await actorRes.json();
					actorLabels.push(actorData.str || actorData.name || actorId);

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
				actorLabels.push(actorId);
			}
		})
	);

	return { actorIds, actorLabels, approverUserIds: [...new Set(approverUserIds)] };
}
