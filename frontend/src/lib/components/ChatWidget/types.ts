export type ChatView = 'closed' | 'window' | 'expanded';

export interface PendingAction {
	id: string;
	action: 'create' | 'attach' | 'import';
	modelKey?: string;
	urlSlug?: string;
	displayName: string;
	items: { id?: string; name: string; description?: string; folder?: string }[];
	status: 'pending' | 'creating' | 'created' | 'error' | 'rejected';
	selectedIndices?: Set<number>;
	results?: { name: string; id?: string; error?: string }[];
	// Folder targeting
	folderId?: string;
	folderName?: string;
	availableFolders?: { id: string; name: string }[];
	// Attach-specific fields
	parentModelKey?: string;
	parentId?: string;
	parentUrlSlug?: string;
	m2mField?: string;
	// Import-specific fields (dry-run counts)
	documentId?: string;
	targetName?: string;
	truncated?: boolean;
	rowCount?: number;
	createdCount?: number;
	updatedCount?: number;
	skippedCount?: number;
	failedCount?: number;
}

export interface PendingChoice {
	id: string;
	field: string;
	label: string;
	items: { id: string; name: string; description?: string }[];
	status: 'pending' | 'selected' | 'done';
	selectedId?: string;
}

export interface ChatAttachment {
	id: string;
	filename: string;
}

export interface PendingAttachment {
	id: string;
	filename: string;
	status: 'uploading' | 'ready' | 'error';
	error?: string;
}

/**
 * Platform-built rendering of a tool result, as sent by the `widget` SSE event
 * and stored in `context_refs` (backend/chat/widgets.py). Fields keep the wire
 * names: a payload is passed as-is to the component registered for its kind.
 */
export interface WidgetHeaderFields {
	title: string;
	list_url: string;
	filters: string[];
	total_count: number;
	/** The arguments of the query behind the widget, sent back to narrow or page it. */
	query: WidgetQuery;
}

export type WidgetQuery = Record<string, unknown>;

export interface WidgetLink {
	id: string;
	name: string;
	url: string;
}

export interface ObjectTableWidget extends WidgetHeaderFields {
	kind: 'object_table';
	columns: string[];
	rows: { id: string; name: string; ref_id: string; url: string; cells: string[] }[];
	page: number;
	total_pages: number;
}

export interface BreakdownWidget extends WidgetHeaderFields {
	kind: 'breakdown';
	series: {
		field: string;
		/** `filter` narrows the query to the bar; a bar without one is not clickable. */
		items: { label: string; count: number; filter?: WidgetQuery }[];
	}[];
}

export interface StatWidget extends WidgetHeaderFields {
	kind: 'stat';
}

export interface RiskMatrixWidget extends WidgetHeaderFields {
	kind: 'risk_matrix';
	name: string;
	/** Axis and level names, lowest first; `grid[probability][impact]` is a level index. */
	probability: string[];
	impact: string[];
	levels: { name: string; hexcolor: string }[];
	grid: number[][];
	scenario_count: number;
	scopes: {
		scope: string;
		rated: number;
		unrated: number;
		cells: {
			probability: number;
			impact: number;
			count: number;
			items: (WidgetLink & { ref_id: string })[];
		}[];
	}[];
}

export interface AuditCardWidget extends WidgetHeaderFields {
	kind: 'audit_card';
	audits: (WidgetLink & {
		framework: string;
		progress: number;
		results: { result: string; count: number }[];
		score: number | null;
		max_score: number | null;
	})[];
}

export interface TimelineGroup {
	count: number;
	items: (WidgetLink & { date: string })[];
}

export interface TimelineWidget extends WidgetHeaderFields {
	kind: 'timeline';
	date_field: string;
	/** ISO dates: the axis runs from `today` to `end`; late items sit before it. */
	today: string;
	end: string;
	/** True when the query's "overdue" filter lists exactly the late items. */
	overdue_drill: boolean;
	overdue: TimelineGroup;
	upcoming: TimelineGroup;
}

export interface FrameworkCoverageWidget {
	kind: 'framework_coverage';
	/** The two frameworks, as asked: how many requirements of each map to the other. */
	frameworks: { name: string; ref_id: string; total: number; mapped: number }[];
}

export interface EmptyWidget extends WidgetHeaderFields {
	kind: 'empty';
}

export type ChatWidgetPayload =
	| ObjectTableWidget
	| BreakdownWidget
	| StatWidget
	| RiskMatrixWidget
	| AuditCardWidget
	| TimelineWidget
	| FrameworkCoverageWidget
	| EmptyWidget;

export interface ChatMessage {
	id: string;
	role: 'user' | 'assistant';
	content: string;
	thinking?: string;
	timestamp: Date;
	contextRefs?: ContextRef[];
	widgets?: ChatWidgetPayload[];
	/** On a user message sent by a click on a widget: the query that click ran. */
	widgetQuery?: WidgetQuery;
	pendingAction?: PendingAction;
	pendingChoice?: PendingChoice;
	attachments?: ChatAttachment[];
}

export interface ContextRef {
	type: string;
	id?: string;
	name: string;
	ref_id?: string;
	score?: number;
	source?: string;
	url?: string;
}

export interface SuggestedAction {
	label: string;
	prompt: string;
	icon: string;
}

export interface ChatSession {
	id: string;
	title: string;
	folder: string;
	message_count: number;
	created_at: string;
}
