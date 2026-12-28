<script lang="ts">
	import { page } from '$app/state';
	import { m } from '#paraglide/messages.js';
	import { canPerformActionOnObject } from '#lib/utils/access-control.js';
	import { getModalStore, type ModalStore } from '#lib/components/Modals/stores.js';
	import { postOps } from './ops';

	interface Props {
		workflowId: string;
		onShowRun?: (run: any, logs: any[]) => void;
		onReplayRun?: (run: any, logs: any[]) => void;
		onPinReference?: (run: any) => void;
		onRunsRefreshed?: (runs: any[]) => void;
		referenceRunId?: string | null;
		// Pin the list to one version (versions-panel navigation).
		filterVersionId?: string | null;
	}

	let {
		workflowId,
		onShowRun,
		onReplayRun,
		onPinReference,
		onRunsRefreshed,
		referenceRunId = null,
		filterVersionId = null
	}: Props = $props();

	async function withLogs(run: any, callback?: (run: any, logs: any[]) => void) {
		if (!callback) return;
		if (!logs[run.id]) await loadLogs(run.id);
		callback(run, logs[run.id] ?? []);
	}

	const modalStore: ModalStore = getModalStore();
	let stopFailed = $state<string | null>(null);

	const waiting = (run: any) =>
		run.status === 'active' && run.active_nodes?.find((active: any) => active.approval);

	const canStop = (run: any) =>
		waiting(run) &&
		canPerformActionOnObject({
			user: page.data?.user,
			action: 'change',
			model: 'workflowtoken',
			object: run
		});

	function stopRun(run: any) {
		modalStore.trigger({
			type: 'confirm',
			title: m.stopWaitingRun(),
			body: m.stopWaitingRunConfirm(),
			response: async (confirmed: boolean) => {
				if (!confirmed) return;
				try {
					const res = await postOps(workflowId, 'stop-run', { token: waiting(run).token });
					stopFailed = res.ok ? null : run.id;
				} catch {
					stopFailed = run.id;
				}
				await refresh();
			}
		});
	}

	let runs = $state<any[]>([]);
	let expandedId = $state<string | null>(null);
	let logs = $state<Record<string, any[]>>({});
	let loading = $state(true);

	export async function refresh() {
		// Called from mount and a polling interval with nothing awaiting the
		// promise: a thrown fetch must not become an unhandled rejection or
		// leave the spinner stuck.
		try {
			const res = await postOps(workflowId, 'list-instances', { workflow: workflowId });
			if (res.ok) {
				const data = await res.json();
				runs = data.results ?? data;
				onRunsRefreshed?.(runs);
				if (expandedId) await loadLogs(expandedId);
			}
		} catch {
			// Transient network failure: keep the current list, the next
			// polling tick retries.
		} finally {
			loading = false;
		}
	}

	async function loadLogs(instanceId: string) {
		const res = await postOps(workflowId, 'instance-logs', { instance: instanceId });
		if (res.ok) logs = { ...logs, [instanceId]: await res.json() };
	}

	async function toggle(instanceId: string) {
		if (expandedId === instanceId) {
			expandedId = null;
			return;
		}
		expandedId = instanceId;
		await loadLogs(instanceId);
	}

	$effect(() => {
		refresh();
		const interval = setInterval(refresh, 4000);
		return () => clearInterval(interval);
	});

	const STATUS_STYLE: Record<string, { icon: string; class: string }> = {
		active: { icon: 'fa-circle-notch fa-spin', class: 'text-primary-500' },
		completed: { icon: 'fa-circle-check', class: 'text-success-500' },
		failed: { icon: 'fa-circle-xmark', class: 'text-error-500' },
		abandoned: { icon: 'fa-circle-minus', class: 'text-surface-500' }
	};

	const WAITING_STYLE = { icon: 'fa-user-clock', class: 'text-warning-500' };

	function relativeTime(iso: string): string {
		const seconds = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
		if (seconds < 60) return `${seconds}s`;
		if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
		if (seconds < 86400) return `${Math.round(seconds / 3600)}h`;
		return `${Math.round(seconds / 86400)}d`;
	}
</script>

<div class="h-60 shrink-0 bg-surface-100-900 overflow-y-auto" data-testid="runs-panel">
	{#if loading}
		<p class="p-4 text-xs text-surface-500">
			<i class="fa-solid fa-spinner fa-spin mr-1"></i>
		</p>
	{:else if !runs.length}
		<p class="p-4 text-xs text-surface-500 text-center mt-6">
			<i class="fa-solid fa-bolt-lightning block text-lg mb-2 opacity-40"></i>
			{m.noRunsYet()}
		</p>
	{:else}
		<ul class="divide-y divide-surface-200-800">
			{#each runs.filter((r) => !filterVersionId || r.version?.id === filterVersionId) as run (run.id)}
				{@const style = waiting(run)
					? WAITING_STYLE
					: (STATUS_STYLE[run.status] ?? STATUS_STYLE.abandoned)}
				<li>
					<!-- Row is a div (not a button): it contains real <button> controls,
					     and interactive elements must not nest inside a button. -->
					<div
						role="button"
						tabindex="0"
						class="w-full flex items-center gap-3 px-4 py-2 text-xs hover:bg-surface-50-950 cursor-pointer text-left"
						onclick={() => toggle(run.id)}
						onkeydown={(e) => e.key === 'Enter' && e.target === e.currentTarget && toggle(run.id)}
					>
						<i class="fa-solid {style.icon} {style.class}"></i>
						<span class="font-mono text-surface-500">{String(run.id).slice(0, 8)}</span>
						<span class="badge preset-tonal text-[9px] uppercase">{run.trigger}</span>
						<span class="text-surface-700-300">
							v{run.version?.version_number ?? '?'}
						</span>
						{#if run.run_as}
							<span class="text-surface-500 shrink-0" title={m.runsAs({ user: run.run_as })}>
								<i class="fa-solid fa-user-shield mr-1 text-[9px] opacity-60"></i>{run.run_as}
							</span>
						{/if}
						{#if run.active_nodes?.length}
							<span class="text-surface-600-400 truncate">
								{#each run.active_nodes as active}
									<span
										class="badge {active.status === 'error'
											? 'preset-tonal-error'
											: 'preset-tonal-warning'} text-[9px] mr-1"
									>
										{active.label}
									</span>
									{#if active.approval}
										<a
											class="anchor text-[10px] mr-1"
											href="/validation-flows/{active.approval.id}"
											onclick={(e) => e.stopPropagation()}
											data-testid="waiting-approval"
										>
											{m.waitingForApproval({ ref: active.approval.ref_id })}
										</a>
									{/if}
								{/each}
							</span>
						{/if}
						<span class="ml-auto text-surface-500 shrink-0">
							{relativeTime(run.created_at)}
						</span>
						{#if stopFailed === run.id}
							<span class="text-error-500 text-[10px]" role="alert">{m.anErrorOccurred()}</span>
						{/if}
						{#if canStop(run)}
							<button
								type="button"
								title={m.stopWaitingRun()}
								aria-label={m.stopWaitingRun()}
								class="btn-icon preset-tonal-error w-6 h-6 text-[10px] shrink-0"
								onclick={(e) => {
									e.stopPropagation();
									stopRun(run);
								}}
								data-testid="stop-run"
							>
								<i class="fa-solid fa-stop"></i>
							</button>
						{/if}
						{#if onPinReference}
							<button
								type="button"
								title={m.useAsReference()}
								class="btn-icon w-6 h-6 text-[10px] shrink-0 {referenceRunId === run.id
									? 'preset-filled-secondary-500'
									: 'preset-tonal'}"
								onclick={(e) => {
									e.stopPropagation();
									onPinReference(run);
								}}
								data-testid="pin-reference"
							>
								<i class="fa-solid fa-thumbtack"></i>
							</button>
						{/if}
						{#if onShowRun}
							<button
								type="button"
								title={m.showRunOnCanvas()}
								class="btn-icon preset-tonal w-6 h-6 text-[10px] shrink-0"
								onclick={(e) => {
									e.stopPropagation();
									withLogs(run, onShowRun);
								}}
								data-testid="show-run"
							>
								<i class="fa-solid fa-eye"></i>
							</button>
						{/if}
						{#if onReplayRun}
							<button
								type="button"
								title={m.replayRun()}
								class="btn-icon preset-tonal w-6 h-6 text-[10px] shrink-0"
								onclick={(e) => {
									e.stopPropagation();
									withLogs(run, onReplayRun);
								}}
								data-testid="replay-run"
							>
								<i class="fa-solid fa-play"></i>
							</button>
						{/if}
						<i
							class="fa-solid fa-chevron-{expandedId === run.id
								? 'up'
								: 'down'} text-surface-400-600"
						></i>
					</div>
					{#if expandedId === run.id}
						<div class="px-6 pb-3 bg-surface-50-950">
							<p class="text-[10px] font-semibold uppercase tracking-wide text-surface-500 py-1">
								{m.runDetails()}
							</p>
							<ol class="space-y-0.5">
								{#each logs[run.id] ?? [] as entry}
									<li class="flex items-start gap-2 text-[11px] font-mono">
										<span class="text-surface-400-600 shrink-0">
											{new Date(entry.created_at).toLocaleTimeString()}
										</span>
										<span
											class="shrink-0 {entry.event_type === 'error'
												? 'text-error-500'
												: entry.event_type === 'run_terminated'
													? 'text-warning-600'
													: entry.event_type === 'action_executed'
														? 'text-success-600'
														: 'text-surface-600-400'}"
										>
											{entry.event_type}
										</span>
										{#if entry.node}
											<span class="text-surface-800-200 shrink-0">
												{entry.node.label || entry.node.type}
											</span>
										{/if}
										{#if entry.message}
											<span class="text-surface-500 truncate">{entry.message}</span>
										{/if}
										{#if entry.data?.message}
											<span class="text-surface-700-300 italic truncate">
												“{entry.data.message}”
											</span>
										{/if}
										{#if entry.data?.created_object_name}
											<span class="badge preset-tonal-success text-[9px]">
												+ {entry.data.created_object_name}
											</span>
										{/if}
										{#if entry.data?.status !== undefined && entry.event_type === 'action_executed'}
											<span
												class="badge {entry.data.status >= 400
													? 'preset-tonal-error'
													: 'preset-tonal-success'} text-[9px]"
											>
												HTTP {entry.data.status}
											</span>
										{/if}
									</li>
								{/each}
							</ol>
						</div>
					{/if}
				</li>
			{/each}
		</ul>
	{/if}
</div>
