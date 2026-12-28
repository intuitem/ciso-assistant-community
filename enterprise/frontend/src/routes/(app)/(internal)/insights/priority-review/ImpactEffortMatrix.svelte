<script lang="ts">
	import { enhance } from '$app/forms';
	import { goto, invalidateAll } from '$app/navigation';
	import { page } from '$app/state';
	import FolderTreeSelect from '#lib/components/Forms/FolderTreeSelect.svelte';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { m } from '#paraglide/messages.js';
	import { untrack } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import { defaults, superForm } from 'sveltekit-superforms';
	import { zod4 as zod } from 'sveltekit-superforms/adapters';
	import { z } from 'zod';

	type Quadrant = 'quick_win' | 'major_project' | 'fill_in' | 'questionable';
	interface Control {
		id: string;
		ref_id: string | null;
		name: string;
		status: string;
		priority: number | null;
		impact: number | null;
		effort: string | null;
		eta: string | null;
		folder: { id?: string; str?: string };
		quadrant: Quadrant | null;
		suggested_priority: number | null;
		editable: boolean;
	}
	type View = 'quick_wins' | 'conflicts' | 'no_priority' | 'unestimated';

	interface Props {
		controls: Control[];
	}

	let { controls }: Props = $props();

	const toastStore = getToastStore();
	const EFFORTS = ['XS', 'S', 'M', 'L', 'XL'];
	const EFFORT_LABELS: Record<string, () => string> = {
		XS: m.extraSmall,
		S: m.small,
		M: m.medium,
		L: m.large,
		XL: m.extraLarge
	};
	const IMPACTS = [5, 4, 3, 2, 1];
	const IMPACT_LABELS: Record<number, () => string> = {
		5: m.veryHigh,
		4: m.high,
		3: m.medium,
		2: m.low,
		1: m.veryLow
	};
	const QUADRANTS: {
		key: Quadrant;
		label: () => string;
		hint: () => string;
		priority: number;
		tint: string;
		dot: string;
	}[] = [
		{
			key: 'quick_win',
			label: m.quickWins,
			hint: m.quickWinsHint,
			priority: 1,
			tint: 'bg-success-500/15 hover:bg-success-500/25',
			dot: 'bg-success-500'
		},
		{
			key: 'major_project',
			label: m.majorProjects,
			hint: m.majorProjectsHint,
			priority: 2,
			tint: 'bg-warning-500/15 hover:bg-warning-500/25',
			dot: 'bg-warning-500'
		},
		{
			key: 'fill_in',
			label: m.fillIns,
			hint: m.fillInsHint,
			priority: 3,
			tint: 'bg-surface-200-800/60 hover:bg-surface-200-800',
			dot: 'bg-surface-400-600'
		},
		{
			key: 'questionable',
			label: m.questionable,
			hint: m.questionableHint,
			priority: 4,
			tint: 'bg-error-500/10 hover:bg-error-500/20',
			dot: 'bg-error-500'
		}
	];
	const QUADRANT_BY_KEY = Object.fromEntries(QUADRANTS.map((q) => [q.key, q]));

	// Only colours empty cells; same rule as AppliedControl.get_quadrant (backend is the source of truth).
	function quadrantOf(impact: number, effort: string) {
		const e = EFFORTS.indexOf(effort) + 1;
		if (impact >= 3) return QUADRANT_BY_KEY[e <= 2 ? 'quick_win' : 'major_project'];
		return QUADRANT_BY_KEY[e >= 4 ? 'questionable' : 'fill_in'];
	}

	const isDone = (c: Control) => c.status === 'active' || c.status === 'deprecated';
	const needsPriority = (c: Control) => c.suggested_priority !== null && c.priority === null;
	const isConflict = (c: Control) =>
		c.suggested_priority !== null && c.priority !== null && c.priority !== c.suggested_priority;
	const isActionable = (c: Control) => c.editable && (needsPriority(c) || isConflict(c));

	let view: View | null = $state(null);
	let quadrant: Quadrant | null = $state(null);
	let cell: { impact: number; effort: string } | null = $state(null);
	let query = $state('');
	let applying = $state(false);
	const selected = new SvelteSet<string>();

	// Pre-select empty priorities only; conflicts need an explicit tick. On reload, only
	// rows that just became eligible are ticked, so the user's own (un)ticks survive edits.
	// A tick is dropped when its row stops being eligible or its priority changed since it
	// was reviewed: apply must never send a priority the user did not see.
	const wasEligible = new Set<string>();
	const reviewedPriority = new Map<string, number | null>();
	$effect(() => {
		const ids = controls.filter((c) => c.editable && needsPriority(c)).map((c) => c.id);
		const priorities = controls.map((c) => [c.id, c.priority] as const);
		untrack(() => {
			const now = new Set(ids);
			for (const [id, priority] of priorities) {
				if (reviewedPriority.has(id) && reviewedPriority.get(id) !== priority) selected.delete(id);
				reviewedPriority.set(id, priority);
			}
			for (const id of wasEligible) if (!now.has(id)) selected.delete(id);
			for (const id of ids) if (!wasEligible.has(id)) selected.add(id);
			wasEligible.clear();
			for (const id of ids) wasEligible.add(id);
		});
	});

	let saving = $state<string | null>(null);
	async function setEstimate(
		c: Control,
		field: 'control_impact' | 'effort',
		select: HTMLSelectElement
	) {
		const raw = select.value;
		const value = raw === '' ? null : field === 'control_impact' ? Number(raw) : raw;
		saving = c.id;
		try {
			const res = await fetch(`/applied-controls/${c.id}/${field}`, {
				method: 'PATCH',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ [field]: value })
			});
			if (!res.ok) throw new Error(String(res.status));
			await invalidateAll();
		} catch (e) {
			console.error('priority review: estimate update failed', e);
			select.value = String((field === 'effort' ? c.effort : c.impact) ?? '');
			toastStore.trigger({ message: m.anErrorOccurred(), background: 'preset-filled-error-500' });
		} finally {
			saving = null;
		}
	}

	const counts = $derived({
		quick_wins: controls.filter((c) => c.quadrant === 'quick_win' && !isDone(c)).length,
		conflicts: controls.filter(isConflict).length,
		no_priority: controls.filter(needsPriority).length,
		unestimated: controls.filter((c) => c.quadrant === null).length
	});

	const grid = $derived.by(() => {
		const g: Record<string, Control[]> = {};
		for (const c of controls) {
			if (c.quadrant) (g[`${c.impact}:${c.effort}`] ??= []).push(c);
		}
		return g;
	});

	const VIEW_FILTERS: Record<View, (c: Control) => boolean> = {
		quick_wins: (c) => c.quadrant === 'quick_win' && !isDone(c),
		conflicts: isConflict,
		no_priority: needsPriority,
		unestimated: (c) => c.quadrant === null
	};

	const rows = $derived.by(() => {
		const q = query.trim().toLowerCase();
		return controls.filter(
			(c) =>
				(!view || VIEW_FILTERS[view](c)) &&
				(!quadrant || c.quadrant === quadrant) &&
				(!cell || (c.impact === cell.impact && c.effort === cell.effort)) &&
				(!q ||
					c.name.toLowerCase().includes(q) ||
					(c.ref_id ?? '').toLowerCase().includes(q) ||
					(c.folder.str ?? '').toLowerCase().includes(q))
		);
	});

	const selectable = $derived(rows.filter(isActionable));
	const toApply = $derived(selectable.filter((c) => selected.has(c.id)));
	const hasFilter = $derived(!!(view || quadrant || cell || query));

	const PAGE_SIZES = [10, 25, 50, 100];
	let pageSize = $state(25);
	let pageIndex = $state(0);
	const pageCount = $derived(Math.max(1, Math.ceil(rows.length / pageSize)));
	const pageRows = $derived(
		rows.slice(Math.min(pageIndex, pageCount - 1) * pageSize).slice(0, pageSize)
	);
	// Back to the first page whenever the filtered set changes.
	$effect(() => {
		rows;
		pageSize;
		pageIndex = 0;
	});

	// FolderTreeSelect needs a SuperForm field; this is a one-field client-only form.
	const folderSchema = z.object({ domain: z.string().optional() });
	const folderForm = superForm(
		defaults({ domain: page.url.searchParams.get('folder') ?? '' }, zod(folderSchema)),
		{ dataType: 'json', taintedMessage: false, validators: zod(folderSchema), SPA: true }
	);

	function setView(v: View) {
		view = view === v ? null : v;
		quadrant = null;
		cell = null;
	}
	function setQuadrant(q: Quadrant) {
		quadrant = quadrant === q ? null : q;
		view = null;
		cell = null;
	}
	function setCell(impact: number, effort: string) {
		cell = cell?.impact === impact && cell?.effort === effort ? null : { impact, effort };
		view = null;
		quadrant = null;
	}
	function clearFilters() {
		view = quadrant = cell = null;
		query = '';
	}
	function toggleAll() {
		const all = selectable.every((c) => selected.has(c.id));
		for (const c of selectable) all ? selected.delete(c.id) : selected.add(c.id);
	}
	function setParam(key: string, value: string | null) {
		const url = new URL(page.url.href);
		value ? url.searchParams.set(key, value) : url.searchParams.delete(key);
		goto(url, { replace: true, reset: false });
	}

	const STATS: { key: View; label: () => string; icon: string; accent: string }[] = [
		{
			key: 'quick_wins',
			label: m.openQuickWins,
			icon: 'fa-bolt',
			accent: 'text-success-600-400'
		},
		{
			key: 'no_priority',
			label: m.noPriorityYet,
			icon: 'fa-flag',
			accent: 'text-primary-600-400'
		},
		{
			key: 'conflicts',
			label: m.priorityConflicts,
			icon: 'fa-triangle-exclamation',
			accent: 'text-warning-600-400'
		},
		{
			key: 'unestimated',
			label: m.notEstimated,
			icon: 'fa-ruler-combined',
			accent: 'text-surface-600-400'
		}
	];
</script>

<main class="flex flex-col gap-6 p-6">
	<header class="flex flex-wrap items-end justify-between gap-4">
		<p class="text-sm text-surface-600-400">{m.priorityReviewSubtitle()}</p>
		<div class="flex flex-wrap items-center gap-4">
			<div class="flex items-center gap-2 text-sm">
				<span class="text-surface-600-400">{m.domain()}</span>
				<div class="w-72">
					<FolderTreeSelect
						form={folderForm}
						field="domain"
						nullable
						writePermission={null}
						onChange={(v) => {
							if ((v || null) !== page.url.searchParams.get('folder'))
								setParam('folder', v || null);
						}}
					/>
				</div>
			</div>
			<label class="flex items-center gap-2 text-sm">
				<input
					type="checkbox"
					class="checkbox"
					checked={page.url.searchParams.get('include_done') === 'true'}
					onchange={(e) => setParam('include_done', e.currentTarget.checked ? 'true' : null)}
				/>
				{m.includeDoneControls()}
			</label>
		</div>
	</header>

	<section class="grid grid-cols-2 gap-3 lg:grid-cols-4" aria-label={m.priorityReview()}>
		{#each STATS as s}
			<button
				type="button"
				class="card flex items-center gap-3 border p-4 text-left transition-colors {view === s.key
					? 'border-primary-500 bg-primary-500/10'
					: 'border-surface-200-800 bg-surface-50-950 hover:border-surface-400-600'}"
				aria-pressed={view === s.key}
				onclick={() => setView(s.key)}
			>
				<i class="fa-solid {s.icon} text-lg {s.accent}" aria-hidden="true"></i>
				<span class="flex flex-col">
					<span class="text-2xl font-semibold leading-none">{counts[s.key]}</span>
					<span class="text-xs text-surface-600-400">{s.label()}</span>
				</span>
			</button>
		{/each}
	</section>

	<section class="grid gap-6 xl:grid-cols-[minmax(0,32rem)_1fr]">
		<div class="card border border-surface-200-800 bg-surface-50-950 p-4">
			<div class="grid grid-cols-[auto_repeat(5,minmax(0,1fr))] gap-1">
				{#each IMPACTS as impact}
					<div class="flex items-center justify-end pr-2 text-xs text-surface-600-400">
						{IMPACT_LABELS[impact]()}
					</div>
					{#each EFFORTS as effort}
						{@const items = grid[`${impact}:${effort}`] ?? []}
						{@const q = quadrantOf(impact, effort)}
						{@const active = cell?.impact === impact && cell?.effort === effort}
						<button
							type="button"
							class="flex aspect-square items-center justify-center rounded-md text-lg font-semibold transition-colors {q.tint} {active
								? 'ring-2 ring-primary-500'
								: ''} {quadrant && quadrant !== q.key ? 'opacity-40' : ''}"
							title="{m.controlImpact()}: {IMPACT_LABELS[impact]()} · {m.effort()}: {EFFORT_LABELS[
								effort
							]()}"
							aria-pressed={active}
							onclick={() => setCell(impact, effort)}
						>
							{#if items.length}{items.length}{/if}
						</button>
					{/each}
				{/each}
				<div></div>
				{#each EFFORTS as effort}
					<div
						class="pt-1 text-center text-xs text-surface-600-400"
						title={EFFORT_LABELS[effort]()}
					>
						{effort}
					</div>
				{/each}
			</div>
			<div class="mt-2 flex justify-between pl-16 text-xs font-medium text-surface-500">
				<span><i class="fa-solid fa-arrow-up mr-1"></i>{m.controlImpact()}</span>
				<span>{m.effort()}<i class="fa-solid fa-arrow-right ml-1"></i></span>
			</div>
		</div>

		<div class="grid grid-rows-4 gap-3">
			{#each QUADRANTS as q}
				{@const n = controls.filter((c) => c.quadrant === q.key).length}
				<button
					type="button"
					class="card flex items-center gap-4 border px-4 py-3 text-left transition-colors {quadrant ===
					q.key
						? 'border-primary-500 bg-primary-500/10'
						: 'border-surface-200-800 bg-surface-50-950 hover:border-surface-400-600'}"
					aria-pressed={quadrant === q.key}
					onclick={() => setQuadrant(q.key)}
				>
					<span class="flex flex-1 flex-col gap-0.5">
						<span class="flex items-center gap-2 font-semibold">
							<span class="h-2.5 w-2.5 rounded-full {q.dot}"></span>
							{q.label()}
						</span>
						<span class="text-xs text-surface-600-400">{q.hint()}</span>
					</span>
					<span class="rounded bg-surface-200-800 px-2 py-0.5 text-xs font-medium">
						{m.suggestedPriority({ priority: `P${q.priority}` })}
					</span>
					<span class="w-10 text-right text-2xl font-semibold">{n}</span>
				</button>
			{/each}
		</div>
	</section>

	<section class="card border border-surface-200-800 bg-surface-50-950">
		<div class="flex flex-wrap items-center gap-3 border-b border-surface-200-800 p-3">
			<input type="search" class="input w-64 text-sm" placeholder={m.search()} bind:value={query} />
			{#if hasFilter}
				<button type="button" class="btn btn-sm preset-tonal" onclick={clearFilters}>
					<i class="fa-solid fa-xmark"></i>{m.clearFilters()}
				</button>
			{/if}
			<span class="text-sm text-surface-600-400">{rows.length} / {controls.length}</span>
			<form
				class="ml-auto"
				method="POST"
				action="?/apply"
				use:enhance={() => {
					applying = true;
					return async ({ result, update }) => {
						applying = false;
						if (result.type === 'success') {
							const updated = Number(result.data?.updated ?? 0);
							const skipped = Number(result.data?.skipped ?? 0);
							toastStore.trigger({
								message:
									m.prioritiesUpdated({ count: updated }) +
									(skipped ? ` · ${m.prioritiesSkipped({ count: skipped })}` : ''),
								background: skipped ? 'preset-filled-warning-500' : 'preset-filled-success-500'
							});
						} else {
							const saved = result.type === 'failure' ? Number(result.data?.updated ?? 0) : 0;
							toastStore.trigger({
								message:
									safeTranslate(
										String((result.type === 'failure' && result.data?.error) || 'anErrorOccurred')
									) + (saved ? ` · ${m.prioritiesUpdated({ count: saved })}` : ''),
								background: 'preset-filled-error-500'
							});
						}
						// failures do not invalidate by default; earlier chunks may be saved
						await update({ reset: false });
						if (result.type !== 'success') await invalidateAll();
					};
				}}
			>
				<input
					type="hidden"
					name="items"
					value={JSON.stringify(
						toApply.map((c) => ({
							id: c.id,
							expected_priority: c.priority,
							suggested_priority: c.suggested_priority
						}))
					)}
				/>
				<button
					type="submit"
					class="btn btn-sm preset-filled-primary-500"
					disabled={!toApply.length || applying}
				>
					<i class="fa-solid {applying ? 'fa-spinner fa-spin' : 'fa-wand-magic-sparkles'}"></i>
					{m.applyNSuggestions({ count: toApply.length })}
				</button>
			</form>
		</div>

		<div class="overflow-x-auto">
			<table class="w-full text-sm">
				<thead class="text-left text-xs uppercase text-surface-600-400">
					<tr class="border-b border-surface-200-800">
						<th class="w-10 p-3">
							<input
								type="checkbox"
								class="checkbox"
								aria-label={m.selectAll()}
								disabled={!selectable.length}
								checked={selectable.length > 0 && selectable.every((c) => selected.has(c.id))}
								onchange={toggleAll}
							/>
						</th>
						<th class="p-3">{m.refId()}</th>
						<th class="p-3">{m.name()}</th>
						<th class="p-3">{m.status()}</th>
						<th class="p-3">{m.controlImpact()}</th>
						<th class="p-3">{m.effort()}</th>
						<th class="p-3">{m.quadrant()}</th>
						<th class="p-3">{m.priority()}</th>
						<th class="p-3">{m.eta()}</th>
					</tr>
				</thead>
				<tbody>
					{#each pageRows as c (c.id)}
						{@const q = c.quadrant ? QUADRANT_BY_KEY[c.quadrant] : null}
						<tr class="border-b border-surface-100-900 hover:bg-surface-100-900/60">
							<td class="p-3">
								{#if isActionable(c)}
									<input
										type="checkbox"
										class="checkbox"
										aria-label={c.name}
										checked={selected.has(c.id)}
										onchange={(e) =>
											e.currentTarget.checked ? selected.add(c.id) : selected.delete(c.id)}
									/>
								{/if}
							</td>
							<td class="whitespace-nowrap p-3 font-mono text-xs text-surface-600-400">
								{c.ref_id ?? ''}
							</td>
							<td class="p-3">
								<a class="font-medium hover:text-primary-500" href="/applied-controls/{c.id}">
									{c.name}
								</a>
								<div class="text-xs text-surface-500">{c.folder.str ?? ''}</div>
							</td>
							<td class="whitespace-nowrap p-3">{safeTranslate(c.status)}</td>
							<td class="whitespace-nowrap p-2">
								{#if c.editable}
									<select
										class="select py-1 text-sm"
										aria-label={m.controlImpact()}
										value={c.impact ?? ''}
										disabled={saving === c.id}
										onchange={(e) => setEstimate(c, 'control_impact', e.currentTarget)}
									>
										<option value="">—</option>
										{#each IMPACTS as i}
											<option value={i}>{IMPACT_LABELS[i]()}</option>
										{/each}
									</select>
								{:else}
									{c.impact ? IMPACT_LABELS[c.impact]() : '—'}
								{/if}
							</td>
							<td class="whitespace-nowrap p-2">
								{#if c.editable}
									<select
										class="select py-1 text-sm"
										aria-label={m.effort()}
										value={c.effort ?? ''}
										disabled={saving === c.id}
										onchange={(e) => setEstimate(c, 'effort', e.currentTarget)}
									>
										<option value="">—</option>
										{#each EFFORTS as e}
											<option value={e}>{e} · {EFFORT_LABELS[e]()}</option>
										{/each}
									</select>
								{:else}
									{c.effort ?? '—'}
								{/if}
							</td>
							<td class="whitespace-nowrap p-3">
								{#if q}
									<span class="inline-flex items-center gap-1.5">
										<span class="h-2 w-2 rounded-full {q.dot}"></span>{q.label()}
									</span>
								{:else}
									<span class="text-surface-500">—</span>
								{/if}
							</td>
							<td class="whitespace-nowrap p-3">
								{#if c.priority}
									<span class="font-medium">P{c.priority}</span>
								{:else}
									<span class="text-surface-500">—</span>
								{/if}
								{#if c.suggested_priority && c.suggested_priority !== c.priority}
									<span
										class="ml-1 inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs {isConflict(
											c
										)
											? 'bg-warning-500/15 text-warning-700-300'
											: 'bg-primary-500/10 text-primary-700-300'}"
										title={isConflict(c) ? m.priorityConflictTooltip() : m.suggested()}
									>
										<i
											class="fa-solid {isConflict(c)
												? 'fa-triangle-exclamation'
												: 'fa-arrow-right'}"
										></i>
										P{c.suggested_priority}
									</span>
								{/if}
							</td>
							<td class="whitespace-nowrap p-3">{c.eta ?? ''}</td>
						</tr>
					{:else}
						<tr>
							<td colspan="9" class="p-8 text-center text-surface-500">{m.noControlsMatch()}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		<div class="flex flex-wrap items-center justify-between gap-3 p-3 text-sm">
			<label class="flex items-center gap-2 text-surface-600-400">
				{m.rowsPerPage()}
				<select class="select w-20 text-sm" bind:value={pageSize}>
					{#each PAGE_SIZES as n}
						<option value={n}>{n}</option>
					{/each}
				</select>
			</label>
			<div class="flex items-center gap-2">
				<button
					type="button"
					class="btn btn-sm preset-tonal"
					disabled={pageIndex === 0}
					onclick={() => (pageIndex -= 1)}
				>
					{m.previous()}
				</button>
				<span class="text-surface-600-400"
					>{Math.min(pageIndex, pageCount - 1) + 1} / {pageCount}</span
				>
				<button
					type="button"
					class="btn btn-sm preset-tonal"
					disabled={pageIndex >= pageCount - 1}
					onclick={() => (pageIndex += 1)}
				>
					{m.next()}
				</button>
			</div>
		</div>
	</section>
</main>
