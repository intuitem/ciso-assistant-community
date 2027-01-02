<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import { page } from '$app/state';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';

	interface Props {
		nodeId: string;
		node: Record<string, any>;
		depth?: number;
		index?: number;
		includeControls?: boolean;
		includeDescriptions?: boolean;
	}

	let {
		nodeId,
		node,
		depth = 0,
		index = 0,
		includeControls = true,
		includeDescriptions = true
	}: Props = $props();

	let expanded: boolean = $state(true);

	const children = $derived(Object.entries(node.children || {}));
	const hasChildren = $derived(children.length > 0);
	const isAssessable = $derived(node.assessable && node.ra_id);
	const returnUrl = $derived(page.url.pathname + page.url.search);
	const editHref = $derived(
		node.ra_id
			? `/requirement-assessments/${node.ra_id}/edit?next=${encodeURIComponent(returnUrl)}`
			: ''
	);
	const isNotApplicable = $derived(node.selected === false || node.result === 'not_applicable');

	function getStatusBadge(status: string): { label: string; classes: string } {
		switch (status) {
			case 'active':
				return {
					label: m.active(),
					classes: 'bg-green-100 text-green-700 dark:bg-green-900 dark:text-green-200'
				};
			case 'in_progress':
				return {
					label: m.inProgress(),
					classes: 'bg-blue-100 text-blue-700 dark:bg-blue-900 dark:text-blue-200'
				};
			case 'on_hold':
				return {
					label: m.onHold(),
					classes: 'bg-yellow-100 text-yellow-700 dark:bg-yellow-900 dark:text-yellow-200'
				};
			case 'deprecated':
				return {
					label: m.deprecated(),
					classes: 'bg-red-100 text-red-700 dark:bg-red-900 dark:text-red-200'
				};
			case 'degraded':
				return {
					label: m.degraded(),
					classes: 'bg-orange-100 text-orange-700 dark:bg-orange-900 dark:text-orange-200'
				};
			case 'to_do':
				return { label: m.toDo(), classes: 'bg-surface-200-800 text-surface-600-400' };
			default:
				return { label: status || '--', classes: 'bg-surface-200-800 text-surface-600-400' };
		}
	}

	const uniqueAppliedControls = $derived(
		(node.applied_controls || []).filter(
			(ac: Record<string, any>, i: number, self: Record<string, any>[]) =>
				self.findIndex((c: Record<string, any>) => c.id === ac.id) === i
		)
	);

	// Visual weight by depth: top-level sections are bold, deeper ones lighter
	const sectionStyles = $derived.by(() => {
		if (depth === 0)
			return 'bg-surface-200-800 text-surface-900-100 border-b-2 border-surface-300-700';
		if (depth === 1)
			return 'bg-surface-100-800 text-surface-900-100 border-b border-surface-200-700';
		return 'bg-surface-50-900 text-surface-700-300 border-b border-surface-100-800';
	});

	const sectionTextSize = $derived(depth === 0 ? 'text-sm font-bold' : 'text-sm font-semibold');
</script>

{#if isAssessable}
	<!-- Leaf row -->
	<tr
		class="border-b border-surface-200-800 transition-colors
			{isNotApplicable
			? 'bg-surface-50-950 text-surface-500'
			: index % 2 === 0
				? 'bg-surface-50-950'
				: 'bg-surface-50-950'}"
	>
		<!-- Ref -->
		<td
			class="px-3 py-2 text-xs font-mono whitespace-nowrap align-top {isNotApplicable
				? 'text-surface-500'
				: 'text-surface-600-400'}"
		>
			<span style="padding-inline-start: {depth * 1}rem">{node.ref_id || ''}</span>
		</td>
		<!-- Requirement -->
		<td
			class="px-3 py-2 text-sm align-top overflow-hidden {isNotApplicable
				? 'text-surface-500'
				: 'text-surface-900-100'}"
		>
			{#if editHref}
				<Anchor breadcrumbAction="push" href={editHref} class="hover:underline">
					<span class="font-medium">{node.name || ''}</span>
				</Anchor>
			{:else}
				<div class="font-medium">{node.name || ''}</div>
			{/if}
			{#if node.description && (includeDescriptions || !node.name)}
				<div class="text-xs mt-0.5 {isNotApplicable ? 'text-surface-400' : 'text-surface-600-400'}">
					{node.description}
				</div>
			{/if}
		</td>
		<!-- Applicable -->
		<td class="px-3 py-2 text-center align-top">
			{#if isNotApplicable}
				<span
					class="inline-flex items-center px-2 py-0.5 rounded text-xs font-semibold bg-red-100 text-red-700 border border-red-200 dark:bg-red-900 dark:text-red-200 dark:border-red-700"
				>
					{m.no()}
				</span>
			{:else}
				<span
					class="inline-flex items-center px-2 py-0.5 rounded text-xs font-semibold bg-green-100 text-green-700 border border-green-200 dark:bg-green-900 dark:text-green-200 dark:border-green-700"
				>
					{m.yes()}
				</span>
			{/if}
		</td>
		<!-- Observation -->
		<td
			class="px-3 py-2 text-sm align-top overflow-hidden {isNotApplicable
				? 'text-surface-500'
				: 'text-surface-600-400'}"
		>
			{#if isNotApplicable && !node.observation}
				<span class="inline-flex items-center gap-1 text-xs text-amber-600 dark:text-amber-400">
					<i class="fas fa-exclamation-triangle text-[10px]"></i>
					{m.observationMissing()}
				</span>
			{:else}
				<span class="break-words whitespace-pre-line">{node.observation || ''}</span>
			{/if}
		</td>
		<!-- Implementation -->
		{#if includeControls}<td class="px-3 py-2 align-top">
				{#if uniqueAppliedControls.length > 0}
					<div class="flex flex-col gap-2.5">
						{#each uniqueAppliedControls as ac}
							{@const statusBadge = getStatusBadge(ac.status)}
							<Anchor
								breadcrumbAction="push"
								href="/applied-controls/{ac.id}?next={encodeURIComponent(returnUrl)}"
								class="flex items-start gap-1.5 hover:underline"
							>
								<span
									class="inline-flex items-center px-1.5 py-0.5 rounded text-xs font-medium whitespace-nowrap flex-shrink-0 {statusBadge.classes}"
								>
									{statusBadge.label}
								</span>
								<span class="text-xs text-surface-700-300 break-words">
									{ac.ref_id ? `${ac.ref_id} ` : ''}{ac.name}
								</span>
							</Anchor>
						{/each}
					</div>
				{:else}
					<span class="text-xs text-surface-400">--</span>
				{/if}
			</td>{/if}
	</tr>
	<!-- An assessable requirement can still carry sub-requirements -->
	{#each children as [childId, childNode], i}
		<svelte:self
			nodeId={childId}
			node={childNode}
			depth={depth + 1}
			index={i}
			{includeControls}
			{includeDescriptions}
		/>
	{/each}
{:else if hasChildren}
	<!-- Section header -->
	<tr class={sectionStyles}>
		<td colspan={includeControls ? 5 : 4} class="px-3 py-2">
			<button
				onclick={() => (expanded = !expanded)}
				class="flex items-center gap-2.5 w-full text-left"
				style="padding-inline-start: {depth * 1}rem"
			>
				<i
					class="fas fa-chevron-right text-xs transition-transform duration-200 text-surface-500
						{expanded ? 'rotate-90' : ''}"
				></i>
				<span class={sectionTextSize}>
					{#if node.ref_id}
						<span class="text-surface-500 font-mono mr-1.5">{node.ref_id}</span>
					{/if}
					{node.name || ''}
				</span>
			</button>
		</td>
	</tr>
	{#if expanded}
		{#each children as [childId, childNode], i}
			<svelte:self
				nodeId={childId}
				node={childNode}
				depth={depth + 1}
				index={i}
				{includeControls}
				{includeDescriptions}
			/>
		{/each}
	{/if}
{/if}
