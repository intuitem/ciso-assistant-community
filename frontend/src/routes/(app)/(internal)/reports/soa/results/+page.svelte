<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import { page } from '$app/state';
	import { goto } from '$app/navigation';
	import ExportModal from '#lib/components/Modals/ExportModal.svelte';
	import { getModalStore } from '#lib/components/Modals/stores.js';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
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

	// Anything the Justification column would show: text, or the "missing" warning on N/A rows
	function hasJustification(nodes: Record<string, any>): boolean {
		return Object.values(nodes).some(
			(n) =>
				(n.assessable &&
					n.ra_id &&
					(n.observation || n.selected === false || n.result === 'not_applicable')) ||
				hasJustification(n.children || {})
		);
	}
	// Print-only: an all-empty Justification column shrinks instead of wasting a quarter of the page
	const narrowJustification = $derived(!hasJustification(tree));
	const narrowAcJustification = $derived(
		!additionalControls.some((ac: Record<string, any>) => ac.observation)
	);
	const returnUrl = $derived(page.url.pathname + page.url.search);
	// Tracked per param by SvelteKit: toggling it does not refetch the SoA.
	const includeControls = $derived(page.url.searchParams.get('include_controls') !== 'false');

	function toggleControls() {
		const url = new URL(page.url.href);
		if (includeControls) url.searchParams.set('include_controls', 'false');
		else url.searchParams.delete('include_controls');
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
				return { label: m.active(), classes: 'bg-green-100 text-green-700' };
			case 'in_progress':
				return { label: m.inProgress(), classes: 'bg-blue-100 text-blue-700' };
			case 'on_hold':
				return { label: m.onHold(), classes: 'bg-yellow-100 text-yellow-700' };
			case 'deprecated':
				return { label: m.deprecated(), classes: 'bg-red-100 text-red-700' };
			case 'degraded':
				return { label: m.degraded(), classes: 'bg-orange-100 text-orange-700' };
			case 'to_do':
				return { label: m.toDo(), classes: 'bg-gray-100 text-gray-600' };
			default:
				return { label: status || '--', classes: 'bg-gray-100 text-gray-600' };
		}
	}

	// The report must always export in light mode. Dropping `.dark` while printing forces
	// both surface pairings (via color-scheme) and dark: utilities to render light.
	let printWasDark = false;
	let printForced = false;
	let printTimeout: ReturnType<typeof setTimeout> | undefined;
	function forceLightForPrint() {
		if (printForced) return;
		printForced = true;
		printWasDark = document.documentElement.classList.contains('dark');
		if (printWasDark) document.documentElement.classList.remove('dark');
	}
	function restoreThemeAfterPrint() {
		if (!printForced) return;
		printForced = false;
		if (printWasDark) document.documentElement.classList.add('dark');
	}

	$effect(() => {
		const handlePrint = () => forceLightForPrint();
		const handleAfterPrint = () => restoreThemeAfterPrint();
		window.addEventListener('beforeprint', handlePrint);
		window.addEventListener('afterprint', handleAfterPrint);
		return () => {
			if (printTimeout) {
				clearTimeout(printTimeout);
				printTimeout = undefined;
			}
			restoreThemeAfterPrint();
			window.removeEventListener('beforeprint', handlePrint);
			window.removeEventListener('afterprint', handleAfterPrint);
		};
	});

	function exportPDF() {
		forceLightForPrint();
		if (printTimeout) clearTimeout(printTimeout);
		printTimeout = setTimeout(() => {
			printTimeout = undefined;
			window.print();
		}, 100);
	}

	function modalExport() {
		const options = [
			{
				titleKey: 'exportSoaPrintable',
				descriptionKey: 'exportSoaPrintableDesc',
				format: 'PDF',
				onclick: exportPDF,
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
		modalStore.trigger({
			type: 'component',
			component: {
				ref: ExportModal,
				props: {
					title: m.exportOptionsTitle(),
					groups: [{ titleKey: 'statementOfApplicability', options }]
				}
			}
		});
	}
</script>

<div class="space-y-6 soa-report">
	<!-- Header -->
	<div class="flex items-start justify-between print:mb-2">
		<div class="flex items-center gap-3">
			<a
				href="/reports/soa"
				class="text-surface-600-400 hover:text-surface-700-300 transition-colors no-print"
				title={m.backToSelection()}
			>
				<i class="fas fa-arrow-left text-lg"></i>
			</a>
			<div>
				<h1 class="text-2xl font-bold text-surface-900-100">{m.statementOfApplicability()}</h1>
				<div class="flex flex-wrap gap-2 mt-1.5">
					{#if metadata.compliance_assessment?.name}
						<span
							class="inline-flex items-center px-2.5 py-1 rounded-md text-xs font-medium bg-blue-50 text-blue-700 border border-blue-200"
						>
							<i class="fas fa-clipboard-check mr-1.5"></i>
							{metadata.compliance_assessment.name}
						</span>
					{/if}
					{#if metadata.framework?.name}
						<span
							class="inline-flex items-center px-2.5 py-1 rounded-md text-xs font-medium bg-indigo-50 text-indigo-700 border border-indigo-200"
						>
							<i class="fas fa-book mr-1.5"></i>
							{metadata.framework.ref_id || metadata.framework.name}
						</span>
					{/if}
					{#if metadata.selected_implementation_groups?.length > 0}
						{#each metadata.selected_implementation_groups as group}
							<span
								class="inline-flex items-center px-2.5 py-1 rounded-md text-xs font-medium bg-amber-50 text-amber-700 border border-amber-200"
							>
								<i class="fas fa-layer-group mr-1.5"></i>
								{group}
							</span>
						{/each}
					{/if}
					{#if metadata.risk_assessments?.length > 0}
						{#each metadata.risk_assessments as raName}
							<span
								class="inline-flex items-center px-2.5 py-1 rounded-md text-xs font-medium bg-red-50 text-red-700 border border-red-200"
							>
								<i class="fas fa-exclamation-triangle mr-1.5"></i>
								{raName}
							</span>
						{/each}
					{/if}
				</div>
			</div>
		</div>
		<div class="flex flex-wrap items-center justify-end gap-2 no-print">
			<label class="flex items-center gap-2 mr-2 text-sm text-surface-700-300 cursor-pointer">
				<input
					type="checkbox"
					class="checkbox"
					checked={includeControls}
					onchange={toggleControls}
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
	<div
		class="bg-surface-50-950 card border border-surface-200-800 overflow-hidden print:border-none print:shadow-none"
	>
		<div class="overflow-x-auto">
			<table
				class="w-full table-fixed border-collapse"
				class:soa-narrow-justification={narrowJustification}
			>
				<colgroup>
					<col class="w-[8%]" /><!-- Ref -->
					<col class={includeControls ? 'w-[22%]' : 'w-[37%]'} /><!-- Requirement -->
					<col class="w-[9%]" /><!-- Applicable -->
					<col class={includeControls ? 'w-[25%]' : 'w-[46%]'} /><!-- Observation -->
					{#if includeControls}<col class="w-[36%]" />{/if}<!-- Implementation -->
				</colgroup>
				<thead class="sticky top-0 z-10 print:static">
					<tr class="bg-surface-200-800 text-surface-900-100 border-b-2 border-surface-300-700">
						<th class="px-3 py-2.5 text-left text-[11px] font-semibold uppercase tracking-wider">
							{m.ref()}
						</th>
						<th class="px-3 py-2.5 text-left text-[11px] font-semibold uppercase tracking-wider">
							{m.referenceControl()}
						</th>
						<th class="px-3 py-2.5 text-center text-[11px] font-semibold uppercase tracking-wider">
							{m.applicable()}
						</th>
						<th class="px-3 py-2.5 text-left text-[11px] font-semibold uppercase tracking-wider">
							{m.justification()}
						</th>
						{#if includeControls}
							<th class="px-3 py-2.5 text-left text-[11px] font-semibold uppercase tracking-wider">
								{m.implementation()}
							</th>
						{/if}
					</tr>
				</thead>
				<tbody>
					{#each treeEntries as [nodeId, node], i}
						<SoaTreeSection {nodeId} {node} depth={0} index={i} {includeControls} />
					{/each}
				</tbody>
			</table>
		</div>
	</div>

	<!-- Additional Controls from Risk Treatment -->
	{#if includeControls && additionalControls.length > 0}
		<div
			class="bg-surface-50-950 card border border-surface-200-800 overflow-hidden print:break-before-page print:border-none print:shadow-none"
		>
			<div class="px-4 py-3 bg-red-50 dark:bg-red-950 border-b border-red-200 dark:border-red-800">
				<div class="flex items-center gap-2">
					<i class="fas fa-shield-halved text-red-600"></i>
					<h2 class="text-lg font-semibold text-surface-900-100">{m.additionalControls()}</h2>
				</div>
				<p class="text-xs text-surface-600-400 mt-1 ml-7 print:ml-0">
					{m.riskTreatmentControlsDescription()}
				</p>
			</div>
			<div class="overflow-x-auto">
				<table
					class="w-full table-fixed border-collapse"
					class:soa-narrow-ac-justification={narrowAcJustification}
				>
					<colgroup>
						<col class="w-[8%]" /><!-- Ref -->
						<col class="w-[22%]" /><!-- Reference Control -->
						<col class="w-[25%]" /><!-- Justification -->
						<col class="w-[10%]" /><!-- Risk Coverage -->
						<col class="w-[35%]" /><!-- Implementation -->
					</colgroup>
					<thead class="sticky top-0 z-10 print:static">
						<tr class="bg-surface-200-800 text-surface-900-100 border-b-2 border-surface-300-700">
							<th class="px-3 py-2.5 text-left text-[11px] font-semibold uppercase tracking-wider">
								Ref
							</th>
							<th class="px-3 py-2.5 text-left text-[11px] font-semibold uppercase tracking-wider">
								{m.referenceControl()}
							</th>
							<th class="px-3 py-2.5 text-left text-[11px] font-semibold uppercase tracking-wider">
								{m.justification()}
							</th>
							<th
								class="px-3 py-2.5 text-center text-[11px] font-semibold uppercase tracking-wider"
							>
								{m.riskCoverage()}
							</th>
							<th class="px-3 py-2.5 text-left text-[11px] font-semibold uppercase tracking-wider">
								{m.implementation()}
							</th>
						</tr>
					</thead>
					<tbody>
						{#each additionalControls as ac, i}
							{@const statusBadge = getStatusBadge(ac.status)}
							<tr
								class="border-b border-surface-200-800 transition-colors print:break-inside-avoid {i %
								2
									? 'soa-odd'
									: ''}"
							>
								<!-- Ref -->
								<td class="px-3 py-2 text-xs font-mono text-surface-600-400 align-top">
									{ac.reference_control?.ref_id || ''}
								</td>
								<!-- Reference Control -->
								<td class="px-3 py-2 text-sm align-top overflow-hidden">
									{#if ac.reference_control}
										<div class="font-medium text-surface-900-100">{ac.reference_control.name}</div>
										{#if ac.reference_control.description}
											<div class="text-xs text-surface-600-400 mt-0.5">
												{ac.reference_control.description}
											</div>
										{/if}
									{:else}
										<span class="text-xs text-gray-300 italic">--</span>
									{/if}
								</td>
								<!-- Justification -->
								<td class="px-3 py-2 text-sm text-surface-600-400 align-top overflow-hidden">
									<span class="break-words">{ac.observation || ''}</span>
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
											class="inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-medium whitespace-nowrap flex-shrink-0 {statusBadge.classes}"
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

<style>
	@media print {
		:global(.no-print),
		:global(nav),
		:global(aside),
		:global(header),
		:global(footer),
		:global(.sidebar),
		:global(#shell-header),
		:global(#page-header),
		:global(.app-bar),
		:global(.app-rail),
		:global(.modal-backdrop) {
			display: none !important;
		}

		/* Defining a margin box also suppresses the browser's own URL/date header and footer */
		@page {
			size: A4 landscape;
			margin: 1.2cm 1cm 1.5cm;
			@bottom-right {
				content: counter(page) ' / ' counter(pages);
				font-size: 8pt;
				color: #555;
			}
		}

		:global(main) {
			padding: 0 !important;
			margin: 0 !important;
			max-width: none !important;
		}

		/* The app shell's own fill, printed when the dialog's "Background graphics" is ticked */
		:global(html),
		:global(body),
		:global(:has(.soa-report)) {
			background: none !important;
		}

		/* Paper output: no fills, no shadows, no icons, ink-only text */
		:global(.soa-report),
		:global(.soa-report *) {
			background: transparent !important;
			box-shadow: none !important;
			color: #000 !important;
		}
		:global(.soa-report i.fas) {
			display: none !important;
		}
		:global(.soa-report .rounded),
		:global(.soa-report .rounded-md) {
			border: none !important;
			padding: 0 !important;
		}
		:global(.soa-report tr) {
			border-color: #ccc !important;
		}
		/* Scroll wrappers make Chrome push whole blocks to the next page (cells keep their clipping) */
		:global(.soa-report div.overflow-x-auto),
		:global(.soa-report div.overflow-hidden) {
			overflow: visible !important;
		}
		/* Long ref_ids (PROC.BCP_EXERCISE) wrap inside their column */
		:global(.soa-report td.font-mono) {
			white-space: normal !important;
			overflow-wrap: anywhere;
		}
		/* The ref_id already carries the depth; the on-screen indent would split it */
		:global(.soa-report td.font-mono > span) {
			padding-left: 0 !important;
		}
		:global(.soa-report [class*='border-red']) {
			border-color: #ccc !important;
		}
		/* Empty Justification column: keep its header, give the width to the content */
		:global(.soa-narrow-justification col:nth-child(4)),
		:global(.soa-narrow-ac-justification col:nth-child(3)) {
			width: 11% !important;
		}
		:global(.soa-narrow-justification col:nth-child(2)),
		:global(.soa-narrow-ac-justification col:nth-child(2)) {
			width: 28% !important;
		}
		:global(.soa-narrow-justification col:nth-child(5)) {
			width: 43% !important;
		}
		/* Without the Implementation column, Requirement takes the rest */
		:global(.soa-narrow-justification col:nth-child(2):nth-last-child(3)) {
			width: 72% !important;
		}
		:global(.soa-narrow-ac-justification col:nth-child(5)) {
			width: 43% !important;
		}
		/* Zebra rows: the one fill kept on paper */
		:global(.soa-report tr.soa-odd) {
			background: #f3f4f6 !important;
			print-color-adjust: exact;
			-webkit-print-color-adjust: exact;
		}
		:global(.soa-report th),
		:global(.soa-report td) {
			padding: 3px 6px !important;
			font-size: 8pt !important;
			line-height: 1.3 !important;
			letter-spacing: 0 !important;
		}
		:global(.soa-report td .flex-col) {
			gap: 2px !important;
		}
		:global(.soa-report td .text-xs),
		:global(.soa-report td .text-\[10px\]) {
			font-size: 7pt !important;
		}
	}
</style>
