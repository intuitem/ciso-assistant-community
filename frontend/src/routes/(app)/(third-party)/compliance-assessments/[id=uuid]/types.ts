export interface Node {
	name: string;
	description?: string;
	urn: string;
	parent_urn?: string;
	implementation_groups?: string[] | null;
	node_content: string;
	assessable: boolean;
	style: string;
	children?: Record<string, Node>;
	status?: string; // Assuming that the status field exists in nodes similar to leaves
	result?: string; // The compliance result for assessable nodes
	extended_result?: string; // Extended audit result (nonconformities, observations, etc.)
	score?: number; // Assuming that the score field exists in nodes similar to leaves
	is_scored?: boolean; // Assuming that the is_scored field exists in nodes similar to leaves
	weight?: number; // Weight multiplier for score calculations
	has_applied_controls?: boolean; // Only emitted when true
	has_evidence?: boolean; // Direct or through applied controls; only emitted when true
}
