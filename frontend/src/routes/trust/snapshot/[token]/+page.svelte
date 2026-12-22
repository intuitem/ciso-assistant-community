<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import { getLocale } from '#paraglide/runtime.js';
	import { applicableCompliance } from '#lib/utils/portalResults.js';
	import ResultBar from '#lib/components/TrustPortal/ResultBar.svelte';
	import TrustShell from '#lib/components/TrustPortal/TrustShell.svelte';
	import SnapshotTreeNode from '#lib/components/TrustPortal/SnapshotTreeNode.svelte';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	const snap = $derived(data.snapshot);
	const summary = $derived(snap.summary ?? {});
	const mode = $derived(snap.display_mode ?? 'both');
	const compliance = $derived(applicableCompliance(summary));

	let collapsed = $state(new Set<string>());
	function toggle(path: string) {
		const next = new Set(collapsed);
		if (next.has(path)) next.delete(path);
		else next.add(path);
		collapsed = next;
	}
	// All section (branch) paths, for expand-all / collapse-all.
	function sectionPaths(nodes: any[], prefix = ''): string[] {
		let out: string[] = [];
		(nodes ?? []).forEach((n, i) => {
			const p = prefix === '' ? String(i) : `${prefix}.${i}`;
			if ((n.children?.length ?? 0) > 0) out = [...out, p, ...sectionPaths(n.children, p)];
		});
		return out;
	}
</script>

<svelte:head>
	<title>{snap.framework_name || snap.name}</title>
</svelte:head>

<TrustShell name={data.portal?.name} branding={data.portal?.branding}>
	<header class="bg-(--portal-accent) bg-(image:--portal-banner) text-(--portal-on-accent)">
		<div class="mx-auto max-w-5xl px-4 py-8 sm:px-6">
			{#if data.portal}
				<a
					href={data.portalHref}
					class="inline-flex min-h-10 items-center gap-2 text-sm hover:underline"
				>
					<i class="fa-solid fa-arrow-left" aria-hidden="true"></i>
					{m.trustBackToPortal({ name: data.portal.name })}
				</a>
			{/if}
			<h1 class="mt-1 text-3xl font-bold tracking-tight break-words sm:text-4xl">
				{snap.framework_name || snap.name}
			</h1>
			{#if snap.synced_at}
				<p class="mt-2 text-sm">
					{m.lastSynced()}: {new Date(snap.synced_at).toLocaleDateString(getLocale(), {
						dateStyle: 'long',
						timeZone: 'UTC'
					})}
				</p>
			{/if}
		</div>
	</header>

	<main class="mx-auto w-full max-w-5xl space-y-8 px-4 py-8 sm:px-6">
		<div>
			<div class="mb-4 flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
				{#if mode !== 'score' && compliance}
					<p>
						<span class="text-4xl font-bold tracking-tight">{compliance.percent}%</span>
						<span class="text-surface-600-400">
							{m.trustApplicableCompliance({
								count: compliance.compliant,
								total: compliance.total
							})}
						</span>
					</p>
				{:else}
					<p class="text-surface-600-400">
						{summary.requirement_count ?? 0}
						{m.requirements()}
					</p>
				{/if}
				<div class="flex flex-wrap items-center gap-3">
					{#if mode !== 'result' && summary.score != null}
						<span class="text-surface-600-400">
							{m.score()}
							<b class="text-surface-900-100">{summary.score}</b>{summary.max_score
								? ` / ${summary.max_score}`
								: ''}
						</span>
					{/if}
					<a
						href={`/trust/snapshot/${data.token}/export?format=csv`}
						class="btn btn-sm preset-tonal"
					>
						<i class="fa-solid fa-file-csv mr-1"></i>CSV
					</a>
					<a
						href={`/trust/snapshot/${data.token}/export?format=xlsx`}
						class="btn btn-sm preset-tonal"
					>
						<i class="fa-solid fa-file-excel mr-1"></i>Excel
					</a>
				</div>
			</div>
			{#if mode !== 'score'}
				<ResultBar {summary} />
			{/if}
		</div>

		<div class="rounded-xl border border-surface-200-800 bg-white p-4 sm:p-6 dark:bg-surface-900">
			{#if (snap.content ?? []).length}
				<div class="mb-2 flex justify-end gap-3 text-xs">
					<button
						type="button"
						onclick={() => (collapsed = new Set())}
						class="text-surface-600-400 hover:underline">{m.expandAll()}</button
					>
					<button
						type="button"
						onclick={() => (collapsed = new Set(sectionPaths(snap.content)))}
						class="text-surface-600-400 hover:underline">{m.collapseAll()}</button
					>
				</div>
				{#each snap.content as root, i}
					<SnapshotTreeNode node={root} path={String(i)} {mode} {collapsed} onToggle={toggle} />
				{/each}
			{:else}
				<p class="text-sm text-surface-600-400">{m.noData()}</p>
			{/if}
		</div>
	</main>
</TrustShell>
