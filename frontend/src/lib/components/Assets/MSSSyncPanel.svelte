<script lang="ts">
	import { invalidateAll } from '$app/navigation';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import { formatDateOrDateTime } from '#lib/utils/datetime.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { m } from '#paraglide/messages.js';
	import { getLocale } from '#paraglide/runtime.js';

	type Row = {
		key: string;
		group: 'audit' | 'measure' | 'risk' | 'homologation';
		label: string;
		field: string;
		current: unknown;
		proposed: unknown;
		changed_here: boolean;
	};
	type Link = {
		configuration: string;
		service: { nom: string; besoinsSecurite?: string } | null;
		indice_cyber: { noteMax: number; total: number } | null;
		skipped_measures: number | null;
		last_synced_at: string | null;
	};

	interface Props {
		assetId: string;
	}

	let { assetId }: Props = $props();

	const toastStore = getToastStore();
	let configurations: { id: string; str: string }[] = $state([]);
	let link: Link | null = $state(null);
	let services: { key: string; summary: string }[] = $state([]);
	let configuration = $state('');
	let service = $state('');
	let rows: Row[] | null = $state(null);
	let kept: Record<string, boolean> = $state({});
	let busy = $state(false);

	const GROUPS = [
		{ group: 'audit', label: () => m.audit() },
		{ group: 'measure', label: () => m.mssMeasures() },
		{ group: 'risk', label: () => m.mssRisks() },
		{ group: 'homologation', label: () => m.accreditation() }
	] as const;
	const FIELD_LABELS: Record<string, () => string> = {
		implementation_groups: () => m.implementationGroups(),
		result: () => m.result(),
		status: () => m.status(),
		due_date: () => m.dueDate(),
		observation: () => m.observation(),
		name: () => m.name(),
		current_impact: () => m.currentImpact(),
		current_proba: () => m.currentProba(),
		justification: () => m.justification(),
		treatment: () => m.treatment(),
		commission_date: () => m.commissionDate(),
		duration_months: () => m.durationMonths(),
		expiry_date: () => m.expiryDate(),
		category: () => m.category()
	};

	function show(field: string, value: unknown): string {
		if (value === null || value === undefined || value === '') return '--';
		if (Array.isArray(value)) return value.join(', ');
		if (field === 'current_impact' || field === 'current_proba') {
			return value === -1 ? m.notRated() : String(Number(value) + 1);
		}
		if (typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value)) {
			return formatDateOrDateTime(value, getLocale());
		}
		return typeof value === 'string' ? safeTranslate(value) : String(value);
	}

	async function call(url: string, init?: RequestInit) {
		const res = await fetch(url, init);
		const body = await res.json().catch(() => ({}));
		if (!res.ok) {
			toastStore.trigger({
				message: safeTranslate(body.error ?? 'anErrorOccurred'),
				background: 'preset-filled-error-500'
			});
			return null;
		}
		return body;
	}

	async function load() {
		const body = await call(`/assets/${assetId}/mss`);
		if (!body) return;
		configurations = body.configurations ?? [];
		link = body.link;
		if (!link && configurations.length) {
			configuration = configurations[0].id;
			const listed = await call(`/assets/${assetId}/mss?services=${configuration}`);
			services = Array.isArray(listed) ? listed : [];
		}
	}

	$effect(() => {
		load();
	});

	async function linkService() {
		busy = true;
		const body = await call(`/assets/${assetId}/mss`, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ configuration, service_id: service })
		});
		busy = false;
		if (body) link = body.link;
	}

	async function unlink() {
		busy = true;
		await fetch(`/assets/${assetId}/mss`, { method: 'DELETE' });
		busy = false;
		link = null;
		rows = null;
		await load();
	}

	async function sync() {
		busy = true;
		const body = await call(`/assets/${assetId}/mss/preview`);
		busy = false;
		if (!body) return;
		rows = body.rows;
		// A change made here is not overwritten unless the reviewer ticks it.
		kept = Object.fromEntries(body.rows.map((r: Row) => [r.key, !r.changed_here]));
		link = link && {
			...link,
			indice_cyber: body.indice_cyber,
			skipped_measures: body.skipped_measures
		};
	}

	const keptKeys = $derived(Object.keys(kept).filter((k) => kept[k]));

	async function apply() {
		busy = true;
		const body = await call(`/assets/${assetId}/mss/apply`, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ keys: keptKeys })
		});
		busy = false;
		if (!body) return;
		toastStore.trigger({
			message: m.mssApplied({ count: body.applied }),
			background: 'preset-filled-success-500'
		});
		rows = null;
		await invalidateAll();
		await load();
	}
</script>

{#if configurations.length || link}
	<section class="card p-4 border border-surface-200-800 space-y-3" data-testid="mss-sync">
		<div class="flex flex-wrap items-center justify-between gap-2">
			<h3 class="font-semibold text-sm">
				<i class="fa-solid fa-shield-halved mr-1"></i>{m.monServiceSecurise()}
			</h3>
			{#if link}
				<div class="flex gap-2">
					<button
						type="button"
						class="btn btn-sm preset-filled-primary-500"
						disabled={busy}
						onclick={sync}><i class="fa-solid fa-rotate mr-1"></i>{m.mssSync()}</button
					>
					<button
						type="button"
						class="btn btn-sm preset-outlined-surface-500"
						disabled={busy}
						onclick={unlink}>{m.mssUnlink()}</button
					>
				</div>
			{/if}
		</div>

		{#if link}
			<dl class="grid grid-cols-2 md:grid-cols-4 gap-4 text-sm">
				<div>
					<dt class="text-xs text-surface-600-400">{m.mssService()}</dt>
					<dd class="font-semibold">{link.service?.nom ?? '--'}</dd>
				</div>
				<div>
					<dt class="text-xs text-surface-600-400">{m.mssIndiceCyber()}</dt>
					<dd class="font-semibold">
						{link.indice_cyber ? `${link.indice_cyber.total} / ${link.indice_cyber.noteMax}` : '--'}
					</dd>
				</div>
				<div>
					<dt class="text-xs text-surface-600-400">{m.mssLastSync()}</dt>
					<dd class="font-semibold">
						{link.last_synced_at ? formatDateOrDateTime(link.last_synced_at, getLocale()) : '--'}
					</dd>
				</div>
			</dl>
		{:else}
			<p class="text-xs text-surface-600-400">{m.mssLinkHelpText()}</p>
			<div class="flex flex-wrap items-center gap-2">
				{#if configurations.length > 1}
					<select class="select w-auto" bind:value={configuration}>
						{#each configurations as c (c.id)}
							<option value={c.id}>{c.str}</option>
						{/each}
					</select>
				{/if}
				<select class="select w-auto" bind:value={service} aria-label={m.mssService()}>
					<option value="">{m.select()}</option>
					{#each services as s (s.key)}
						<option value={s.key}>{s.summary}</option>
					{/each}
				</select>
				<button
					type="button"
					class="btn btn-sm preset-filled-primary-500"
					disabled={busy || !service}
					onclick={linkService}>{m.mssLink()}</button
				>
			</div>
		{/if}

		{#if rows}
			{#if rows.length === 0}
				<p class="text-sm text-surface-600-400">{m.mssInSync()}</p>
			{:else}
				{#each GROUPS as g (g.group)}
					{@const groupRows = rows.filter((r) => r.group === g.group)}
					{#if groupRows.length}
						<details class="group" open={g.group !== 'measure' || groupRows.length <= 12}>
							<summary class="cursor-pointer text-sm font-semibold py-1">
								{g.label()} <span class="badge preset-tonal text-xs">{groupRows.length}</span>
							</summary>
							<table class="w-full text-sm">
								<thead class="text-xs text-surface-600-400 text-left">
									<tr>
										<th class="w-6"></th>
										<th class="py-1 pr-3"></th>
										<th class="py-1 pr-3">{m.mssHere()}</th>
										<th class="py-1">{m.monServiceSecurise()}</th>
									</tr>
								</thead>
								<tbody class="divide-y divide-surface-200-800">
									{#each groupRows as r (r.key)}
										<tr>
											<td class="py-1">
												<input
													type="checkbox"
													class="checkbox"
													bind:checked={kept[r.key]}
													aria-label={r.key}
												/>
											</td>
											<td class="py-1 pr-3">
												{#if r.label}<span class="font-mono text-xs">{r.label}</span> ·{/if}
												{FIELD_LABELS[r.field]?.() ?? r.field}
												{#if r.changed_here}
													<span
														class="badge preset-tonal-warning text-xs"
														title={m.mssChangedHereHelpText()}>{m.mssChangedHere()}</span
													>
												{/if}
											</td>
											<td class="py-1 pr-3 text-surface-600-400">{show(r.field, r.current)}</td>
											<td class="py-1 font-semibold">{show(r.field, r.proposed)}</td>
										</tr>
									{/each}
								</tbody>
							</table>
						</details>
					{/if}
				{/each}
				<div class="flex flex-wrap items-center justify-between gap-2">
					{#if link?.skipped_measures}
						<p class="text-xs text-surface-600-400">
							{m.mssSkippedMeasures({ count: link.skipped_measures })}
						</p>
					{/if}
					<button
						type="button"
						class="btn btn-sm preset-filled-success-500 ml-auto"
						disabled={busy}
						onclick={apply}>{m.mssApply({ count: keptKeys.length })}</button
					>
				</div>
			{/if}
		{/if}
	</section>
{/if}
