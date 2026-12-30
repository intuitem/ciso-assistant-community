<script lang="ts">
	import { afterNavigate } from '$app/navigation';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import GroupedBarChart from '#lib/components/Chart/GroupedBarChart.svelte';
	import ModelTable from '#lib/components/ModelTable/ModelTable.svelte';
	import TierBadge from '#lib/components/ModelTable/field/TierBadge.svelte';
	import { goto } from '#lib/utils/breadcrumbs.js';
	import {
		progressChart,
		projectsHref,
		SITUATIONS,
		tierChart,
		type SecurityOverview
	} from '#lib/utils/projectSecurity.js';
	import { listViewFields } from '#lib/utils/table.js';
	import { m } from '#paraglide/messages.js';
	import type { PageData } from './$types';
	import ComplianceCell from './ComplianceCell.svelte';
	import IssuesCell from './IssuesCell.svelte';
	import NextCell from './NextCell.svelte';
	import SituationCell from './SituationCell.svelte';
	import StepsCell from './StepsCell.svelte';

	interface Props {
		data: PageData;
	}

	let { data }: Props = $props();

	const overview = $derived(data.overview as SecurityOverview);
	const counts = $derived(overview.counts);
	const tiers = $derived(tierChart(overview));
	const progress = $derived(progressChart(overview));

	const { folder, main_asset__security_tier, security_status, filtering_labels } =
		listViewFields.projects.filters!;
	const FILTERS = { folder, main_asset__security_tier, security_status, filtering_labels };
	const COLUMNS = {
		name: 'project',
		folder: 'domain',
		tier: 'securityTier',
		situation: 'situation',
		progress: 'securityPath',
		compliance: 'compliance',
		issues: 'projectOpenIssues',
		next: 'nextAction'
	};
	const CELLS = {
		tier: TierBadge,
		situation: SituationCell,
		progress: StepsCell,
		compliance: ComplianceCell,
		issues: IssuesCell,
		next: NextCell
	};

	// Remounts the table, whose filters are read once, at creation. Keyed on the visits
	// rather than the query: the same figure clicked again must open its list again.
	// Shallow ones are the table writing its own filters.
	let visits = $state(0);
	afterNavigate(({ from, to, shallow }) => {
		if (!shallow && from?.route.id === to?.route.id) visits++;
	});

	const openList = (href: string | undefined) => {
		if (href) goto(href, { label: m.projectSecurity(), breadcrumbAction: 'push' });
	};
</script>

{#snippet chart(name: string, title: string, scope: string, stack: typeof tiers, empty: string)}
	<section class="card bg-surface-50-950 border border-surface-200-800 shadow-sm rounded-lg p-4">
		<div class="flex flex-wrap items-baseline justify-between gap-2 mb-2">
			<h2 class="font-semibold">{title}</h2>
			<span class="text-sm text-surface-600-400">{scope}</span>
		</div>
		{#if stack.series.length}
			<div style="height: {stack.categories.length * 2.75 + 6}rem">
				<GroupedBarChart
					{name}
					categories={stack.categories}
					series={stack.series}
					colors={stack.colors}
					horizontal
					showValues
					stack="projects"
					onSelect={(row, segment) => openList(stack.hrefAt(row, segment))}
				/>
			</div>
		{:else}
			<p class="py-8 text-center text-sm text-surface-600-400">{empty}</p>
		{/if}
	</section>
{/snippet}

<div class="space-y-5">
	<div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
		{#each Object.entries(SITUATIONS) as [status, { label, hint, icon, color }] (status)}
			<Anchor
				href={projectsHref({ status })}
				label={m.projectSecurity()}
				aria-label="{label()}: {counts[status]}. {hint()}"
				data-testid="project-security-{status}"
				class="card bg-surface-50-950 border border-surface-200-800 hover:border-primary-500 shadow-sm rounded-lg p-4 flex flex-col"
			>
				<span class="font-medium {color}"><i class="fa-solid {icon} mr-2"></i>{label()}</span>
				<span class="text-3xl font-bold tabular-nums text-surface-950-50">{counts[status]}</span>
				<span class="text-sm text-surface-600-400">{hint()}</span>
			</Anchor>
		{/each}
	</div>

	<section class="card bg-surface-50-950 border border-surface-200-800 shadow-sm rounded-lg p-4">
		<div class="flex flex-wrap items-baseline justify-between gap-2 mb-2">
			<h2 class="font-semibold">
				{m.openProjects()}
				<span class="font-normal text-surface-600-400 tabular-nums">{counts.open}</span>
			</h2>
			<span class="text-sm text-surface-600-400"
				>{m.mostUrgentFirst()} · {m.basedOnWorkYouCanView()}</span
			>
		</div>
		{#key visits}
			<ModelTable
				URLModel="projects"
				baseEndpoint="/projects/security"
				source={{ head: COLUMNS, body: [] }}
				fields={Object.keys(COLUMNS)}
				fieldComponents={CELLS}
				tableFilters={FILTERS}
				syncFiltersToUrl
				unsortableColumns={Object.keys(COLUMNS)}
				displayActions={false}
				disableCreate
				disableEdit
				disableDelete
			/>
		{/key}
	</section>

	<div class="grid grid-cols-1 lg:grid-cols-2 gap-5">
		{@render chart(
			'projectSecurityTiers',
			m.securityTiersByDomain(),
			m.projects(),
			tiers,
			m.noResultFound()
		)}
		{@render chart(
			'projectSecuritySteps',
			m.securityStepsByTier(),
			m.qualifiedProjects(),
			progress,
			m.noQualifiedProject()
		)}
	</div>
</div>
