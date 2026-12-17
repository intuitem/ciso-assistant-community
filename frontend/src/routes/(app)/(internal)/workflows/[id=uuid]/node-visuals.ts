// Shared node/edge visual constants for the builder canvas and the read-only
// library graph preview. The two build their flow nodes from different data
// shapes (live domain vs export shape), so their mappers stay separate — but
// the edge styling and node-type labels are identical and live here.
import { MarkerType } from '@xyflow/svelte';
import { m } from '#paraglide/messages.js';

export const EDGE_STYLE = 'stroke: var(--color-surface-500); stroke-width: 2;';
export const EDGE_MARKER = { type: MarkerType.ArrowClosed, color: 'var(--color-surface-600)' };

// Exits of an approval step, in display order. Ids are the edges' source_port.
export const APPROVAL_EXITS: { id: string; icon: string; label: () => string }[] = [
	{ id: 'approved', icon: 'fa-check', label: m.approved },
	{ id: 'rejected', icon: 'fa-xmark', label: m.rejected },
	{ id: 'changes', icon: 'fa-pencil', label: m.approvalChangesRequested },
	{ id: 'expired', icon: 'fa-clock', label: m.expired }
];

// n8n port order: done on top, the loop-back (each) port below it.
export const LOOP_PORTS = [
	{ id: 'done', icon: 'fa-flag-checkered', label: m.loopPortDone },
	{ id: 'each', icon: 'fa-rotate', label: m.loopPortEach }
];

/** Fixed output ports: their id is stored as source_port, never as a branch. */
export const PORT_IDS = new Set([...APPROVAL_EXITS, ...LOOP_PORTS].map((port) => port.id));

export const isApproval = (node: any): boolean =>
	node?.type === 'action' && node.action_config?.type === 'request_approval';

/** Which canvas component draws a node, from its domain or export shape. */
export function flowNodeType(node: any): string {
	if (node.type === 'end') return 'terminal';
	if (node.type === 'loop' || isApproval(node)) return 'ports';
	return ['trigger', 'condition'].includes(node.type) ? node.type : 'step';
}

export const nodeLabel = (node: any): string =>
	node.label ||
	(isApproval(node) ? m.requestApproval() : NODE_TYPE_LABELS[node.type]?.()) ||
	node.type;

export const NODE_TYPE_LABELS: Record<string, () => string> = {
	trigger: m.workflowNodeTrigger,
	end: m.workflowNodeEnd,
	task: m.workflowNodeTask,
	condition: m.workflowNodeCondition,
	loop: m.workflowNodeLoop,
	action: m.workflowNodeAction,
	subprocess: m.workflowNodeSubprocess,
	event: m.workflowNodeEvent
};
