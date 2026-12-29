<script lang="ts">
	import { goto, refreshAll, preloadData } from '$app/navigation';
	import { navigating, page } from '$app/state';
	import { deserialize } from '$app/forms';
	import { getModalStore, type ModalStore } from '#lib/components/Modals/stores.js';
	import NewRevisionModal from '#lib/components/Modals/NewRevisionModal.svelte';
	import ExportModal, { type ExportGroup } from '#lib/components/Modals/ExportModal.svelte';
	import RingProgress from '#lib/components/DataViz/RingProgress.svelte';
	import ComplianceOverview from '#lib/components/DataViz/ComplianceOverview.svelte';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { formatDateOrDateTime } from '#lib/utils/datetime.js';
	import { getLocale } from '#paraglide/runtime.js';
	import type { ModalComponent, ModalSettings } from '#lib/components/Modals/stores.js';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import DetailView from '#lib/components/DetailView/DetailView.svelte';
	import { m } from '#paraglide/messages.js';
	import AuditTableMode from '../../../(third-party)/compliance-assessments/[id=uuid]/table-mode/+page.svelte';
	import TreeView from '#lib/components/TreeView/TreeView.svelte';
	import TreeViewItem from '#lib/components/TreeView/TreeViewItem.svelte';
	import type { Actions, PageData } from './$types';

	interface Props {
		data: PageData;
		form: Actions;
	}

	let { data, form }: Props = $props();

	// Offered whenever there is a questionnaire: representatives may be added later,
	// and sending is what wires them in. The backend explains when nobody is assigned.
	const mailing = Boolean(data.data.compliance_assessment);

	const reviewAssignments = $derived(data.reviewAssignments ?? []);
	const reviewHref = $derived(
		reviewAssignments.length === 1
			? `/auditee-assessments/${reviewAssignments[0].id}`
			: `/compliance-assessments/${data.data.compliance_assessment?.id}/assignments`
	);

	const modalStore: ModalStore = getModalStore();
	const toastStore = getToastStore();
	let isCloning = $state(false);

	async function createRevision(values: { name: string; version: string }) {
		isCloning = true;
		try {
			const body = new FormData();
			body.set('name', values.name);
			body.set('version', values.version);
			const res = await fetch('?/clone', { method: 'POST', body });
			const result = deserialize(await res.text());
			const cloned = (result.type === 'success' ? result.data : null) as {
				cloneStatus?: number;
				cloneBody?: { id?: string; error?: string; name?: string[]; version?: string[] };
			} | null;
			if (cloned?.cloneStatus === 201) {
				await refreshAll();
				goto(`/entity-assessments/${cloned.cloneBody?.id}`);
			} else {
				const body = cloned?.cloneBody;
				toastStore.trigger({
					message: body?.error || body?.name?.[0] || body?.version?.[0] || m.anErrorOccurred(),
					background: 'preset-filled-error-500',
					timeout: 5000
				});
			}
		} finally {
			isCloning = false;
		}
	}

	function handleClone() {
		const modalComponent: ModalComponent = {
			ref: NewRevisionModal,
			props: {
				initialName: data.data.name,
				initialVersion: data.data.version ?? '1.0',
				onSubmit: createRevision
			}
		};
		const modal: ModalSettings = { type: 'component', component: modalComponent };
		modalStore.trigger(modal);
	}

	function buildExportGroups(): ExportGroup[] {
		const auditId = data.data.compliance_assessment?.id;
		if (!auditId) return [];
		return [
			{
				titleKey: 'entityAssessment',
				options: [
					{
						titleKey: 'exportAuditAttestation',
						descriptionKey: 'exportAuditAttestationDesc',
						format: 'PDF' as const,
						href: `/compliance-assessments/${auditId}/export/posture-pdf?profile=attestation`,
						testId: 'export-option-attestation-pdf'
					},
					{
						titleKey: 'exportAuditPosture',
						descriptionKey: 'exportAuditPostureDesc',
						format: 'PDF' as const,
						href: `/compliance-assessments/${auditId}/export/posture-pdf?profile=full`,
						testId: 'export-option-posture-pdf'
					}
				]
			}
		];
	}

	function modalExport(): void {
		const modalComponent: ModalComponent = {
			ref: ExportModal,
			props: { title: m.exportOptionsTitle(), groups: buildExportGroups() }
		};
		modalStore.trigger({ type: 'component', component: modalComponent });
	}
</script>

<div class="flex flex-col space-y-4 whitespace-pre-line">
	<DetailView {data} {mailing}>
		{#snippet widgets()}
			{#if data.data.compliance_assessment}
				<div class="flex flex-col h-full justify-center items-center gap-4 p-2">
					<div class="flex flex-row justify-center gap-6">
						<div class="flex flex-col items-center w-32">
							<span class="text-xs text-surface-600-400">{m.completion()}</span>
							<RingProgress
								name="ea_completion"
								value={data.data.completion ?? 0}
								max={100}
								isPercentage
								strokeWidth={26}
								fontSize={26}
								color="#6366f1"
							/>
						</div>
						<div class="flex flex-col items-center w-32">
							<!-- The table's wording: `reviewProgress` renders as just "Progress". -->
							<span class="text-xs text-surface-600-400">{m.auditReviewProgress()}</span>
							<RingProgress
								name="ea_review"
								value={data.data.review_progress ?? 0}
								max={100}
								isPercentage
								strokeWidth={26}
								fontSize={26}
								color="#10b981"
							/>
						</div>
					</div>
					<div class="flex flex-col items-center gap-1 text-xs">
						{#if data.data.assignment_status}
							<span class="text-surface-600-400">{m.assignmentStatus()}</span>
							<span class="badge preset-tonal-secondary">
								{safeTranslate(data.data.assignment_status)}
							</span>
						{/if}
						{#if data.data.questionnaire_sent_at}
							<span class="text-surface-600-400" data-testid="questionnaire-sent-at">
								{m.questionnaireLastSent({
									date: formatDateOrDateTime(data.data.questionnaire_sent_at, getLocale()) ?? ''
								})}
							</span>
						{/if}
					</div>
					{#if data.data.compliance_overview}
						<ComplianceOverview overview={data.data.compliance_overview} name="ea_compliance" />
					{/if}
				</div>
			{:else}
				<ComplianceOverview overview={null} name="ea_compliance" />
			{/if}
		{/snippet}
		{#snippet actions()}
			{#if data.data.compliance_assessment}
				<button
					type="button"
					class="btn btn-quiet h-fit"
					onclick={modalExport}
					data-testid="export-button"
				>
					<i class="fa-solid fa-download mr-2 text-sky-500"></i>{m.exportButton()}
				</button>
				<button
					class="btn btn-quiet h-fit"
					onclick={handleClone}
					disabled={isCloning}
					data-testid="clone-assessment-button"
				>
					<i class="fa-solid fa-copy mr-2 text-fuchsia-500"></i>{m.newRevision()}
				</button>
			{/if}
			{#if reviewAssignments.length > 0}
				<a href={reviewHref} class="btn btn-quiet h-fit">
					<i class="fa-solid fa-clipboard-check mr-2 text-blue-500"></i>{m.reviewResponses()}
				</a>
			{/if}
		{/snippet}
	</DetailView>
	{#if data.data.compliance_assessment}
		<div class="card px-6 py-4 bg-surface-50-950 flex flex-row justify-between shadow-lg w-full">
			<TreeView>
				<TreeViewItem
					alwaysDisplayCaret={true}
					caretOpen=""
					caretClosed="-rotate-90"
					onToggle={async () => {
						const href = `/compliance-assessments/${data.data.compliance_assessment.id}/table-mode`;
						const result = await preloadData(href);
						// A shallow goto would cancel a navigation the user started meanwhile
						if (navigating.to) return;
						if (result.type === 'loaded' && result.status === 200) {
							goto(page.url.href, { shallow: true, state: { auditTableMode: result.data } });
						} else {
							// Something went wrong, try navigating
							goto(href);
						}
					}}
				>
					<span class="font-semibold text-lg select-none">{m.questionnaire()}</span>
					{#snippet childrenSlot()}
						{#if Object.hasOwn(page?.state, 'auditTableMode')}
							<div class="max-h-192 overflow-y-scroll">
								<AuditTableMode
									{form}
									data={page?.state?.auditTableMode}
									actionPath={`/compliance-assessments/${data.data.compliance_assessment.id}/table-mode`}
									shallow
									questionnaireOnly
									invalidateAll={false}
								/>
							</div>
						{/if}
					{/snippet}
				</TreeViewItem>
			</TreeView>
		</div>
	{/if}
</div>
