<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import { page } from '$app/state';
	import { goto } from '$app/navigation';
	import ExportModal from '#lib/components/Modals/ExportModal.svelte';
	import { getModalStore } from '#lib/components/Modals/stores.js';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import SoaExtractModal from './SoaExtractModal.svelte';
	import SoaTreeSection from './SoaTreeSection.svelte';
	import type { PageData } from './$types';

	interface Props {
		data: PageData;
	}

	let { data }: Props = $props();

	const modalStore = getModalStore();

	const tree = $derived(data.soaData.tree || {});
	const metadata = $derived(data.soaData.metadata || {});
	const treeEntries = $derived(Object.entries(tree));
	const additionalControls = $derived(data.soaData.additional_controls || []);

	const returnUrl = $derived(page.url.pathname + page.url.search);
	// Tracked per param by SvelteKit: toggling it does not refetch the SoA.
	const includeControls = $derived(page.url.searchParams.get('include_controls') !== 'false');

	const includeMetadata = $derived(page.url.searchParams.get('include_metadata') !== 'false');

	const includeDescriptions = $derived(
		page.url.searchParams.get('include_descriptions') !== 'false'
	);

	function toggle(param: string, included: boolean) {
		const url = new URL(page.url.href);
		if (included) url.searchParams.set(param, 'false');
		else url.searchParams.delete(param);
		goto(url, { replace: true, reset: false });
	}

	function exportHref(format: string) {
		const params = new URLSearchParams(page.url.search);
		params.set('format', format);
		return `/reports/soa/results/export?${params}`;
	}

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

	function extractModal() {
		modalStore.trigger({
			type: 'component',
			component: {
				ref: SoaExtractModal,
				props: {
					organization: metadata.organization ?? '',
					standard: metadata.framework?.ref_id || metadata.framework?.name || '',
					version: metadata.compliance_assessment?.version ?? ''
				}
			}
		});
	}

	function modalExport() {
		const options = [
			{
				titleKey: 'exportSoaPrintable',
				descriptionKey: 'exportSoaPrintableDesc',
				format: 'PDF',
				href: exportHref('pdf'),
				testId: 'export-option-pdf'
			},
			{
				titleKey: 'exportTableXlsx',
				descriptionKey: 'exportTableXlsxDesc',
				format: 'XLSX',
				href: exportHref('xlsx'),
				testId: 'export-option-xlsx'
			},
			{
				titleKey: 'exportTableCsv',
				descriptionKey: 'exportSoaCsvDesc',
				format: 'CSV',
				href: exportHref('csv'),
				testId: 'export-option-csv'
			},
			{
				titleKey: 'exportSoaMarkdown',
				descriptionKey: 'exportSoaMarkdownDesc',
				format: 'MD',
				href: exportHref('md'),
				testId: 'export-option-md'
			}
		];
		const extractOptions = [
			{
				titleKey: 'soaPublicExtract',
				descriptionKey: 'soaPublicExtractDesc',
				format: 'PDF',
				onclick: extractModal,
				testId: 'export-option-extract'
			}
		];
		modalStore.trigger({
			type: 'component',
			component: {
				ref: ExportModal,
				props: {
					title: m.exportOptionsTitle(),
					groups: [
						{ titleKey: 'statementOfApplicability', options },
						{ titleKey: 'soaForPublication', options: extractOptions }
					]
				}
			}
		});
	}
</script>

<div class="space-y-6">
	<!-- Header -->
	<div class="flex items-start justify-between">
		<div class="flex items-center gap-3">
			<a
				href="/reports/soa"
				class="text-surface-600-400 hover:text-surface-700-300 transition-colors"
				title={m.backToSelection()}
			>
				<i class="fas fa-arrow-left text-lg"></i>
			</a>
			<div>
				<h1 class="text-2xl font-bold text-surface-900-100">{m.statementOfApplicability()}</h1>
				<div class="flex flex-wrap gap-2 mt-1.5">
					{#if includeMetadata && metadata.compliance_assessment?.name}
						<span
							class="inline-flex items-center px-2.5 py-1 rounded-md text-xs font-medium bg-blue-50 text-blue-700 border border-blue-200 dark:bg-blue-950 dark:text-blue-300 dark:border-blue-800"
						>
							<i class="fas fa-clipboard-check mr-1.5"></i>
							{metadata.compliance_assessment.name}
						</span>
					{/if}
					{#if metadata.framework?.name}
						<span
							class="inline-flex items-center px-2.5 py-1 rounded-md text-xs font-medium bg-indigo-50 text-indigo-700 border border-indigo-200 dark:bg-indigo-950 dark:text-indigo-300 dark:border-indigo-800"
						>
							<i class="fas fa-book mr-1.5"></i>
							{metadata.framework.ref_id || metadata.framework.name}
						</span>
					{/if}
					{#if includeMetadata && metadata.selected_implementation_groups?.length > 0}
						{#each metadata.selected_implementation_groups as group}
							<span
								class="inline-flex items-center px-2.5 py-1 rounded-md text-xs font-medium bg-amber-50 text-amber-700 border border-amber-200 dark:bg-amber-950 dark:text-amber-300 dark:border-amber-800"
							>
								<i class="fas fa-layer-group mr-1.5"></i>
								{group}
							</span>
						{/each}
					{/if}
					{#if includeMetadata && metadata.risk_assessments?.length > 0}
						{#each metadata.risk_assessments as raName}
							<span
								class="inline-flex items-center px-2.5 py-1 rounded-md text-xs font-medium bg-red-50 text-red-700 border border-red-200 dark:bg-red-950 dark:text-red-300 dark:border-red-800"
							>
								<i class="fas fa-exclamation-triangle mr-1.5"></i>
								{raName}
							</span>
						{/each}
					{/if}
				</div>
			</div>
		</div>
		<div class="flex flex-wrap items-center justify-end gap-2">
			<label class="flex items-center gap-2 mr-2 text-sm text-surface-700-300 cursor-pointer">
				<input
					type="checkbox"
					class="checkbox"
					checked={includeMetadata}
					onchange={() => toggle('include_metadata', includeMetadata)}
					data-testid="soa-include-metadata"
				/>
				{m.soaAuditDetails()}
			</label>
			<label class="flex items-center gap-2 mr-2 text-sm text-surface-700-300 cursor-pointer">
				<input
					type="checkbox"
					class="checkbox"
					checked={includeDescriptions}
					onchange={() => toggle('include_descriptions', includeDescriptions)}
					data-testid="soa-include-descriptions"
				/>
				{m.soaDescriptions()}
			</label>
			<label class="flex items-center gap-2 mr-2 text-sm text-surface-700-300 cursor-pointer">
				<input
					type="checkbox"
					class="checkbox"
					checked={includeControls}
					onchange={() => toggle('include_controls', includeControls)}
					data-testid="soa-include-controls"
				/>
				{m.appliedControls()}
			</label>
			<button type="button" class="btn btn-quiet" onclick={modalExport} data-testid="export-button">
				<i class="fa-solid fa-download mr-2 text-sky-500"></i>{m.exportButton()}
			</button>
		</div>
	</div>

	<!-- SoA Table -->
	<div class="bg-surface-50-950 card border border-surface-200-800 overflow-hidden">
		<div class="overflow-x-auto">
			<table class="w-full table-fixed border-collapse">
				<colgroup>
					<col class="w-28" /><!-- Ref: fixed width, fits refs such as A.5.10 -->
					<col class={includeControls ? 'w-[22%]' : 'w-[37%]'} /><!-- Requirement -->
					<col class="w-[9%]" /><!-- Applicable -->
					<col class={includeControls ? 'w-[25%]' : 'w-[46%]'} /><!-- Observation -->
					{#if includeControls}<col class="w-[36%]" />{/if}<!-- Implementation -->
				</colgroup>
				<thead class="sticky top-0 z-10">
					<tr class="bg-surface-200-800 text-surface-900-100 border-b-2 border-surface-300-700">
						<th class="px-3 py-2.5 text-left text-xs font-semibold">
							{m.ref()}
						</th>
						<th class="px-3 py-2.5 text-left text-xs font-semibold">
							{m.referenceControl()}
						</th>
						<th class="px-3 py-2.5 text-center text-xs font-semibold">
							{m.applicable()}
						</th>
						<th class="px-3 py-2.5 text-left text-xs font-semibold">
							{m.justification()}
						</th>
						{#if includeControls}
							<th class="px-3 py-2.5 text-left text-xs font-semibold">
								{m.implementation()}
							</th>
						{/if}
					</tr>
				</thead>
				<tbody>
					{#each treeEntries as [nodeId, node], i}
						<SoaTreeSection
							{nodeId}
							{node}
							depth={0}
							index={i}
							{includeControls}
							{includeDescriptions}
						/>
					{/each}
				</tbody>
			</table>
		</div>
	</div>

	<!-- Additional Controls from Risk Treatment -->
	{#if includeControls && additionalControls.length > 0}
		<div class="bg-surface-50-950 card border border-surface-200-800 overflow-hidden">
			<div class="px-4 py-3 bg-red-50 dark:bg-red-950 border-b border-red-200 dark:border-red-800">
				<div class="flex items-center gap-2">
					<i class="fas fa-shield-halved text-red-600"></i>
					<h2 class="text-lg font-semibold text-surface-900-100">{m.additionalControls()}</h2>
				</div>
				<p class="text-xs text-surface-600-400 mt-1 ml-7">
					{m.riskTreatmentControlsDescription()}
				</p>
			</div>
			<div class="overflow-x-auto">
				<table class="w-full table-fixed border-collapse">
					<colgroup>
						<col class="w-[8%]" /><!-- Ref -->
						<col class="w-[22%]" /><!-- Reference Control -->
						<col class="w-[25%]" /><!-- Justification -->
						<col class="w-[10%]" /><!-- Risk Coverage -->
						<col class="w-[35%]" /><!-- Implementation -->
					</colgroup>
					<thead class="sticky top-0 z-10">
						<tr class="bg-surface-200-800 text-surface-900-100 border-b-2 border-surface-300-700">
							<th class="px-3 py-2.5 text-left text-xs font-semibold">
								{m.ref()}
							</th>
							<th class="px-3 py-2.5 text-left text-xs font-semibold">
								{m.referenceControl()}
							</th>
							<th class="px-3 py-2.5 text-left text-xs font-semibold">
								{m.justification()}
							</th>
							<th class="px-3 py-2.5 text-center text-xs font-semibold">
								{m.riskCoverage()}
							</th>
							<th class="px-3 py-2.5 text-left text-xs font-semibold">
								{m.implementation()}
							</th>
						</tr>
					</thead>
					<tbody>
						{#each additionalControls as ac}
							{@const statusBadge = getStatusBadge(ac.status)}
							<tr class="border-b border-surface-200-800 transition-colors">
								<!-- Ref -->
								<td class="px-3 py-2 text-xs font-mono text-surface-600-400 align-top">
									{ac.reference_control?.ref_id || ''}
								</td>
								<!-- Reference Control -->
								<td class="px-3 py-2 text-sm align-top overflow-hidden">
									{#if ac.reference_control}
										<div class="font-medium text-surface-900-100">{ac.reference_control.name}</div>
										{#if ac.reference_control.description && (includeDescriptions || !ac.reference_control.name)}
											<div class="text-xs text-surface-600-400 mt-0.5">
												{ac.reference_control.description}
											</div>
										{/if}
									{:else}
										<span class="text-xs text-surface-500">--</span>
									{/if}
								</td>
								<!-- Justification -->
								<td class="px-3 py-2 text-sm text-surface-600-400 align-top overflow-hidden">
									<span class="break-words whitespace-pre-line">{ac.observation || ''}</span>
								</td>
								<!-- Risk Coverage -->
								<td class="px-3 py-2 text-center align-top">
									{#if ac.risk_scenarios?.length > 0}
										<span class="text-sm font-semibold text-surface-700-300">
											{ac.risk_scenarios.length}
										</span>
									{:else}
										<span class="text-xs text-surface-500">--</span>
									{/if}
								</td>
								<!-- Implementation -->
								<td class="px-3 py-2 align-top">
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
								</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		</div>
	{/if}
</div>
