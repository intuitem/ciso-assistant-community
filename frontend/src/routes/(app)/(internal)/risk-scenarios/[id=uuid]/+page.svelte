<script lang="ts">
	import { page } from '$app/state';
	import { URL_MODEL_MAP } from '#lib/utils/crud.js';
	import type { ActionData, PageData } from './$types';

	import { safeTranslate } from '#lib/utils/i18n.js';
	import { m } from '#paraglide/messages.js';
	import { getLocale } from '#paraglide/runtime.js';
	import { formatDate, formatDateOrDateTime } from '#lib/utils/datetime.js';
	import { IS_ASSIGNED_FILTER, type ListViewFilterConfig } from '#lib/utils/table.js';

	import ModelTable from '#lib/components/ModelTable/ModelTable.svelte';
	import { isDark } from '#lib/utils/helpers.js';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';

	import MarkdownRenderer from '#lib/components/MarkdownRenderer.svelte';
	import AuditTrailButton from '#lib/components/AuditTrail/AuditTrailButton.svelte';
	import { hasRelationGraph } from '#lib/components/RelationsGraph/relations.js';
	import CommentsPanel from '#lib/components/CommentsPanel/CommentsPanel.svelte';
	import RiskAcceptancesSection from '#lib/components/RiskAcceptances/RiskAcceptancesSection.svelte';
	import RelatedRequirements from '#lib/components/RiskScenarios/RelatedRequirements.svelte';
	import ObjectValidationFlows from '#lib/components/ValidationFlows/ObjectValidationFlows.svelte';

	import { goto } from '$app/navigation';
	import { openRiskAcceptanceModal } from '#lib/utils/riskAcceptance.js';

	import { onMount, setContext } from 'svelte';
	import LateEtaCell from './LateEtaCell.svelte';
	import { canPerformActionOnObject } from '#lib/utils/access-control.js';
	import { countMasked, isMaskedPlaceholder } from '#lib/utils/related-visibility.js';
	import {
		getModalStore,
		type ModalComponent,
		type ModalSettings,
		type ModalStore
	} from '#lib/components/Modals/stores.js';
	import { Progress } from '@skeletonlabs/skeleton-svelte';
	import SyncToActionsRiskModal from '#lib/components/Modals/SyncToActionsRiskModal.svelte';
	import { defaults } from 'sveltekit-superforms';
	import { zod4 as zod } from 'sveltekit-superforms/adapters';
	import { z } from 'zod';

	interface Props {
		data: PageData;
		form: ActionData;
	}

	let { data, form }: Props = $props();

	/** Applied control statuses meaning "not implemented yet" ('--' is "Undefined"). */
	const PENDING_CONTROL_STATUSES = ['to_do', 'in_progress', 'on_hold', '--'];

	const SCENARIO_CONTROL_FIELDS = ['ref_id', 'name', 'status', 'owner', 'eta', 'effort'];

	type RiskValue = { name?: string; hexcolor?: string } | null | undefined;
	type ControlEta = { eta: string | null; status: string };

	const targetTreatmentDate: string | null = $derived(data.scenario.target_treatment_date ?? null);

	function isLateForTarget({ eta, status }: ControlEta): boolean {
		return (
			targetTreatmentDate !== null &&
			PENDING_CONTROL_STATUSES.includes(status) &&
			!!eta &&
			eta > targetTreatmentDate
		);
	}
	setContext('isLateForTarget', isLateForTarget);

	const lateExtraControlsCount = $derived(
		(data.scenario.applied_controls as ControlEta[]).filter(isLateForTarget).length
	);

	function latestEta(controls: ControlEta[]): string | null {
		return controls.reduce<string | null>(
			(latest, { eta }) => (eta && (latest === null || eta > latest) ? eta : latest),
			null
		);
	}

	/** Latest extra control ETA, or the latest existing one when there are no extra ETAs. */
	const effectiveTreatmentDate = $derived(
		latestEta(data.scenario.applied_controls) ?? latestEta(data.scenario.existing_applied_controls)
	);

	const extraControlsFilters: Record<string, ListViewFilterConfig> = $derived(
		targetTreatmentDate === null
			? {}
			: {
					misses_target_treatment_date: {
						...IS_ASSIGNED_FILTER,
						props: { ...IS_ASSIGNED_FILTER.props, label: 'missesTargetTreatmentDate' }
					}
				}
	);

	const modalStore: ModalStore = getModalStore();

	let relationsOpen = $state(false);
	const showRelations = $derived(
		Boolean(page.data?.featureflags?.relations_graph) && hasRelationGraph('risk-scenarios')
	);

	const user = page.data.user;
	const model = URL_MODEL_MAP['risk-scenarios'];
	const canEditObject: boolean = $derived(
		canPerformActionOnObject({
			user,
			action: 'change',
			model: model.name,
			object: data.scenario
		})
	);
	const canCreateAcceptance = $derived(
		canPerformActionOnObject({
			user,
			action: 'add',
			model: 'riskacceptance',
			object: data.scenario
		})
	);
	const NO_VALUE_COLOR = '#A9A9A9';
	const probaColors = Object.fromEntries(
		data.riskMatrix.probability.map((prob) => [prob.name, prob.hexcolor])
	);
	const impactColors = Object.fromEntries(
		data.riskMatrix.impact.map((impact) => [impact.name, impact.hexcolor])
	);

	function levelBadge(colors: Record<string, string | undefined>, level?: { name?: string }) {
		const bg = level?.name ? colors[level.name] : NO_VALUE_COLOR;
		return bg
			? { class: isDark(bg) ? 'text-white' : 'text-surface-950', style: `background-color: ${bg}` }
			: { class: 'bg-surface-200-800 text-surface-950-50', style: '' };
	}

	let classesCellText = $derived((backgroundHexColor: string) => {
		return isDark(backgroundHexColor) ? 'text-white' : 'text-surface-950';
	});
	function handleKeydown(event: KeyboardEvent) {
		if (event.metaKey || event.ctrlKey) return;
		if (document.activeElement?.tagName !== 'BODY') return;
		// Check if the pressed key is 'e' and the edit button should be displayed

		if (event.key === 'e' && canEditObject) {
			event.preventDefault();
			goto(`${page.url.pathname}/edit?next=${page.url.pathname}`);
		}
	}

	let syncingToActionsIsLoading = $state(false);

	async function modalConfirmSyncToActions(id: string, action: string): Promise<void> {
		const appliedControlsSync = await fetch(`/risk-scenarios/${page.params.id}/sync-to-actions`, {
			method: 'POST'
		}).then((response) => {
			if (response.ok) {
				return response.json();
			} else {
				throw new Error('Failed to fetch applied controls sync data');
			}
		});
		const hiddenControls = countMasked(appliedControlsSync.changes);
		const schema = z.object({ reset_residual: z.boolean().default(false) });
		const modalComponent: ModalComponent = {
			ref: SyncToActionsRiskModal,
			props: {
				_form: defaults({ reset_residual: false }, zod(schema)),
				schema,
				id: id,
				debug: false,
				URLModel: 'risk-scenarios',
				formAction: action,
				listProps: {
					// The controls the user can see by name, the others as a count.
					items: [
						...appliedControlsSync.changes
							.filter((ac) => !isMaskedPlaceholder(ac))
							.map((ac) => ac.name),
						...(hiddenControls ? [m.objectsNotVisible({ count: hiddenControls })] : [])
					],
					message: m.theFollowingControlsWillBeMovedToExisting()
				}
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			// Data
			title: m.syncToAppliedControls(),
			body: m.syncToAppliedControlsRiskScenarioMessage({
				count: data.scenario.applied_controls.length //change this
			}),
			response: (r: boolean) => {
				syncingToActionsIsLoading = r;
			}
		};
		modalStore.trigger(modal);
	}

	$effect(() => {
		if (syncingToActionsIsLoading === true && (form || form?.error))
			syncingToActionsIsLoading = false;
	});

	function modalRequestRiskAcceptance(): void {
		openRiskAcceptanceModal(modalStore, {
			folderId: data.scenario.folder.id,
			riskScenarioIds: [page.params.id]
		});
	}

	onMount(() => {
		// Add event listener when component mounts
		window.addEventListener('keydown', handleKeydown);

		// Cleanup event listener when component is destroyed
		return () => {
			window.removeEventListener('keydown', handleKeydown);
		};
	});
</script>

<div class="flex flex-col space-y-3">
	{#if data.scenario.risk_assessment?.is_locked}
		<div
			class="alert bg-yellow-100 border border-yellow-300 text-yellow-800 px-4 py-3 rounded-lg shadow-sm"
		>
			<div class="flex items-center">
				<i class="fa-solid fa-lock text-yellow-600 mr-2"></i>
				<span class="font-medium">{m.lockedAssessment()}</span>
				<span class="ml-2 text-sm">{m.lockedRiskScenarioMessage()}</span>
			</div>
		</div>
	{/if}
	<div
		class="flex flex-col sm:flex-row card justify-between px-4 py-2 bg-surface-50-950 shadow-lg gap-4"
	>
		<div class="flex flex-col space-y-4 min-w-0 flex-1">
			<span class="flex flex-row flex-wrap gap-x-8 gap-y-2">
				<div>
					<p class="text-sm font-semibold text-surface-400-600">{m.refId()}</p>
					<p class="font-semibold">{data.scenario.ref_id}</p>
				</div>
				<div>
					<p class="text-sm font-semibold text-surface-400-600">{m.name()}</p>
					<p class="font-semibold">{data.scenario.name}</p>
				</div>
			</span>
			<div>
				<p class="text-sm font-semibold text-surface-400-600">{m.description()}</p>
				{#if data.scenario.description}
					<p class="whitespace-pre-line">
						<MarkdownRenderer content={data.scenario.description} />
					</p>
				{:else}
					<p class="text-surface-400-600 italic text-sm">{m.noDescription()}</p>
				{/if}
			</div>
			<RiskAcceptancesSection riskAcceptances={data.riskAcceptances} />
		</div>
		<div class="flex flex-col space-y-2 sm:self-start shrink-0">
			{#if canEditObject}
				<Anchor
					href={`${page.url.pathname}/edit?next=${page.url.pathname}`}
					class="btn preset-filled-primary-500 h-fit mt-1"
					data-testid="edit-button"
					><i class="fa-solid fa-pen-to-square mr-2"></i> {m.edit()}</Anchor
				>
				{#if !data.scenario.risk_assessment?.is_locked}
					<button
						class="btn btn-quiet h-fit"
						onclick={async () => {
							await modalConfirmSyncToActions(data.scenario.id, '?/syncToActions');
						}}
					>
						<span class="mr-2">
							{#if syncingToActionsIsLoading}
								<Progress value={null}>
									<Progress.Circle class="[--size:--spacing(6)] -ml-2">
										<Progress.CircleTrack />
										<Progress.CircleRange class="stroke-white" />
									</Progress.Circle>
								</Progress>
							{:else}
								<i class="fa-solid fa-arrows-rotate mr-2"></i>
							{/if}
						</span>
						{m.syncToAppliedControls()}
					</button>
				{/if}
			{/if}
			{#if canCreateAcceptance && !data.scenario.risk_assessment?.is_locked}
				<button
					class="btn btn-quiet h-fit"
					onclick={() => modalRequestRiskAcceptance()}
					data-testid="request-risk-acceptance-button"
				>
					<i class="fa-solid fa-signature mr-2 text-violet-500"></i>
					{m.requestRiskAcceptance()}
				</button>
			{/if}
			<ObjectValidationFlows
				form={data.validationFlowForm}
				model={data.validationFlowModel}
				flows={data.validationFlows}
			/>
			<AuditTrailButton
				model="risk-scenarios"
				objectId={data.scenario.id}
				folderId={data.scenario.folder?.id ?? user.root_folder_id}
			/>
			{#if showRelations}
				<button
					type="button"
					class="btn btn-quiet h-fit"
					data-testid="relations-button"
					onclick={() => (relationsOpen = true)}
				>
					<i class="fa-solid fa-circle-nodes mr-2 text-purple-500"></i>{m.relationsGraph()}
				</button>
			{/if}
		</div>
	</div>

	<div class="flex flex-col sm:flex-row gap-2">
		<div class="card px-4 py-2 bg-surface-50-950 shadow-lg w-full sm:w-2/5">
			<h4 class="h4 font-semibold">{m.scope()}</h4>
			<div class="flex flex-row flex-wrap gap-x-4 gap-y-2 justify-start">
				<span>
					<p class="text-sm font-semibold text-surface-400-600">{m.folder()}</p>
					<Anchor class="anchor text-sm font-semibold" href="/folders/{data.scenario.folder.id}"
						>{data.scenario.folder.str}</Anchor
					>
				</span>
				{#if data.scenario.risk_assessment.perimeter}
					<span>
						<p class="text-sm font-semibold text-surface-400-600">{m.perimeter()}</p>
						<Anchor
							class="anchor text-sm font-semibold"
							href="/perimeters/{data.scenario.risk_assessment.perimeter.id}"
							>{data.scenario.risk_assessment.perimeter.str}</Anchor
						>
					</span>
				{/if}
				<span>
					<p class="text-sm font-semibold text-surface-400-600">{m.riskAssessment()}</p>
					<Anchor
						class="anchor text-sm font-semibold"
						href="/risk-assessments/{data.scenario.risk_assessment.id}"
						>{data.scenario.risk_assessment.str}</Anchor
					>
				</span>
				<span>
					<p class="text-sm font-semibold text-surface-400-600">{m.version()}</p>
					<p class="text-sm font-semibold">{data.scenario.version}</p>
				</span>
			</div>
			{#if data.scenario.operational_scenario}
				<div class="mt-4 pt-4 border-t border-surface-200-800">
					<p class="text-sm font-semibold text-surface-400-600">{m.operationalScenario()}</p>
					<Anchor
						class="anchor text-sm font-semibold"
						href="/operational-scenarios/{data.scenario.operational_scenario.id}"
						>{data.scenario.operational_scenario.name}</Anchor
					>
				</div>
			{/if}
		</div>
		<div class="card px-4 py-2 bg-surface-50-950 shadow-lg w-full sm:w-3/5">
			<h4 class="h4 font-semibold">{m.status()}</h4>
			<div class="grid grid-cols-[repeat(4,minmax(0,max-content))] gap-x-4 gap-y-2">
				<div>
					<p class="text-sm font-semibold text-surface-400-600">{m.lastUpdate()}</p>
					<p class="text-sm font-semibold">
						{formatDate(new Date(data.scenario.updated_at), true, getLocale())}
					</p>
				</div>
				<div>
					<span class=" text-sm text-surface-400-600 font-semibold">{m.owner()}</span>
					<ul>
						{#each data.scenario.owner as owner}
							<li class="text-xs font-semibold">{owner.str}</li>
						{/each}
					</ul>
				</div>
				<div>
					<p class="text-sm font-semibold text-surface-400-600">{m.treatmentStatus()}</p>
					<p class="text-sm font-semibold">
						{safeTranslate(data.scenario.treatment)}
					</p>
				</div>
				<div>
					<p class="text-sm font-semibold text-surface-400-600">{m.targetTreatmentDate()}</p>
					<p class="text-sm font-semibold">
						{formatDateOrDateTime(targetTreatmentDate, getLocale()) ?? '--'}
					</p>
					{#if effectiveTreatmentDate}
						<p
							class="text-xs font-semibold {targetTreatmentDate !== null &&
							effectiveTreatmentDate > targetTreatmentDate
								? 'text-warning-700 dark:text-warning-500'
								: 'text-success-700 dark:text-success-400'}"
							title={m.effectiveTreatmentDateHelpText()}
						>
							{m.effectiveTreatmentDate({
								date: formatDateOrDateTime(effectiveTreatmentDate, getLocale()) ?? ''
							})}
						</p>
					{/if}
				</div>
			</div>
		</div>
	</div>
	<div class="flex flex-col sm:flex-row gap-2">
		<div
			class="card px-4 py-2 bg-surface-50-950 shadow-lg w-full sm:w-1/2 max-h-96 overflow-y-auto"
		>
			<h4 class="h4 font-semibold">{m.assets()}</h4>
			<ModelTable
				source={data.tables['assets']}
				hideFilters={true}
				URLModel="assets"
				baseEndpoint="/assets?risk_scenarios={page.params.id}"
			/>
		</div>
		<div
			class="card px-4 py-2 bg-surface-50-950 shadow-lg space-y-4 w-full sm:w-1/2 max-h-96 overflow-y-auto"
		>
			<h4 class="h4 font-semibold">{m.threats()}</h4>
			<ModelTable
				source={data.tables['threats']}
				hideFilters={true}
				URLModel="threats"
				baseEndpoint="/threats?risk_scenarios={page.params.id}"
			/>
		</div>
	</div>
	<div class="card px-4 py-2 bg-surface-50-950 shadow-lg max-w-full max-h-96 overflow-y-auto">
		<h4 class="h4 font-semibold">{m.vulnerabilities()}</h4>
		<ModelTable
			source={data.tables['vulnerabilities']}
			hideFilters={true}
			URLModel="vulnerabilities"
			baseEndpoint="/vulnerabilities?risk_scenarios={page.params.id}"
		/>
	</div>
	<div class="card px-4 py-2 bg-surface-50-950 shadow-lg max-w-full max-h-96 overflow-y-auto">
		<h4 class="h4 font-semibold">{m.securityExceptions()}</h4>
		<ModelTable
			source={data.tables['security-exceptions']}
			hideFilters={true}
			URLModel="security-exceptions"
			baseEndpoint="/security-exceptions?risk_scenarios={page.params.id}"
		/>
	</div>

	<div class="flex flex-col sm:flex-row gap-2">
		<div class="card px-4 py-2 bg-surface-50-950 shadow-lg w-full flex-1">
			<h4 class="h4 font-semibold">{m.riskOrigin()}</h4>
			{#if data.scenario.risk_origin}
				<p class="font-semibold text-surface-600-400">
					{safeTranslate(data.scenario.risk_origin.name)}
				</p>
				{#if data.scenario.risk_origin.description}
					<p class="text-sm text-surface-600-400 mt-1">{data.scenario.risk_origin.description}</p>
				{/if}
			{:else}
				<p class="text-surface-400-600 italic text-sm">{m.undefined()}</p>
			{/if}
		</div>
		<div class="card px-4 py-2 bg-surface-50-950 shadow-lg w-full flex-1 max-h-96 overflow-y-auto">
			<h4 class="h4 font-semibold">{m.antecedentScenarios()}</h4>
			{#if data.scenario.antecedent_scenarios && data.scenario.antecedent_scenarios.length > 0}
				<ul class="space-y-1">
					{#each data.scenario.antecedent_scenarios as antecedent}
						<li>
							<Anchor class="anchor text-sm font-semibold" href="/risk-scenarios/{antecedent.id}">
								{antecedent.ref_id ? `${antecedent.ref_id} - ` : ''}{antecedent.name}
							</Anchor>
						</li>
					{/each}
				</ul>
			{:else}
				<p class="text-surface-400-600 italic text-sm">{m.noAntecedentScenarios()}</p>
			{/if}
		</div>
		{#if page.data?.featureflags?.threat_modeling}
			<div
				class="card px-4 py-2 bg-surface-50-950 shadow-lg w-full flex-1 max-h-96 overflow-y-auto"
			>
				<h4 class="h4 font-semibold">{m.threatModel()}</h4>
				{#if data.scenario.threat_models && data.scenario.threat_models.length > 0}
					<ul class="space-y-1">
						{#each data.scenario.threat_models as threatModel}
							<li class="flex items-center gap-2">
								<Anchor class="anchor text-sm font-semibold" href="/threat-models/{threatModel.id}">
									{threatModel.str}
								</Anchor>
								<Anchor
									class="anchor text-xs text-surface-600-400"
									href="/threat-models/{threatModel.id}/graph"
								>
									<i class="fa-solid fa-diagram-project mr-1"></i>{m.graph()}
								</Anchor>
							</li>
						{/each}
					</ul>
				{:else}
					<p class="text-surface-400-600 italic text-sm">{m.undefined()}</p>
				{/if}
			</div>
		{/if}
	</div>

	{#snippet riskEquation(proba: RiskValue, impact: RiskValue, level: RiskValue, levelLabel: string)}
		<div class="flex flex-row flex-wrap items-end gap-3">
			<p class="flex flex-col items-stretch">
				<span class="text-sm text-center font-semibold text-surface-400-600">{m.probability()}</span
				>
				<span
					class="inline-block text-xs font-semibold text-center px-2 py-1 rounded min-w-16 {levelBadge(
						probaColors,
						proba
					).class}"
					style={levelBadge(probaColors, proba).style}
				>
					{proba ? safeTranslate(proba.name) : '--'}
				</span>
			</p>
			<i class="fa-solid fa-xmark mb-1.5"></i>
			<p class="flex flex-col items-stretch">
				<span class="text-sm text-center font-semibold text-surface-400-600">{m.impact()}</span>
				<span
					class="inline-block text-xs font-semibold text-center px-2 py-1 rounded min-w-16 {levelBadge(
						impactColors,
						impact
					).class}"
					style={levelBadge(impactColors, impact).style}
				>
					{impact ? safeTranslate(impact.name) : '--'}
				</span>
			</p>
			<i class="fa-solid fa-equals mb-1.5"></i>
			<p class="flex flex-col items-stretch">
				<span class="text-sm text-center font-semibold text-surface-400-600 whitespace-nowrap"
					>{levelLabel}</span
				>
				<span
					class="text-xs text-center font-semibold px-2 py-1 rounded min-w-20 {level?.hexcolor
						? classesCellText(level.hexcolor)
						: ''}"
					style="background-color: {level?.hexcolor || NO_VALUE_COLOR}"
				>
					{level ? safeTranslate(level.name) : '--'}
				</span>
			</p>
		</div>
	{/snippet}

	{#if page.data?.featureflags?.inherent_risk}
		<div
			class="card px-4 py-3 bg-surface-50-950 shadow-lg flex flex-wrap items-center gap-x-8 gap-y-2"
		>
			<h4 class="h4 font-semibold flex items-center gap-2 sm:min-w-56">
				<i class="fa-solid fa-fire text-base text-orange-400"></i>{m.inherentRisk()}
			</h4>
			{@render riskEquation(
				data.scenario.inherent_proba,
				data.scenario.inherent_impact,
				data.scenario.inherent_level,
				m.inherentRiskLevel()
			)}
		</div>
	{/if}

	<RelatedRequirements
		relatedRequirements={data.relatedRequirements}
		suggestedControls={data.suggestedControls}
		suggestedLikelihood={data.suggestedLikelihood.results}
		currentProba={data.suggestedLikelihood.current}
		canEdit={canEditObject}
	/>

	<div class="card px-4 py-3 bg-surface-50-950 shadow-lg flex flex-col gap-2">
		<div class="flex flex-wrap items-center gap-x-8 gap-y-2">
			<h4 class="h4 font-semibold flex items-center gap-2 sm:min-w-56">
				<i class="fa-solid fa-gauge-high text-base text-amber-500"></i>{m.currentRisk()}
			</h4>
			{@render riskEquation(
				data.scenario.current_proba,
				data.scenario.current_impact,
				data.scenario.current_level,
				m.currentRiskLevel()
			)}
		</div>
		<hr class="my-2" />
		<p class="text-sm font-semibold text-surface-400-600">{m.existingControls()}</p>
		<ModelTable
			source={data.tables['risk_scenarios_e']}
			URLModel="applied-controls"
			baseEndpoint="/applied-controls?risk_scenarios_e={page.params.id}"
			fields={SCENARIO_CONTROL_FIELDS}
			columnStateKey="risk-scenario-existing-controls"
		/>
	</div>
	<div class="card px-4 py-3 bg-surface-50-950 shadow-lg flex flex-col gap-2">
		<div class="flex flex-wrap items-center gap-x-8 gap-y-2">
			<h4 class="h4 font-semibold flex items-center gap-2 sm:min-w-56">
				<i class="fa-solid fa-shield-halved text-base text-emerald-500"></i>{m.residualRisk()}
			</h4>
			{@render riskEquation(
				data.scenario.residual_proba,
				data.scenario.residual_impact,
				data.scenario.residual_level,
				m.residualRiskLevel()
			)}
		</div>
		<hr class="my-2" />
		<p class="text-sm font-semibold text-surface-400-600">{m.extraAppliedControls()}</p>
		<ModelTable
			source={data.tables['risk_scenarios']}
			URLModel="applied-controls"
			baseEndpoint="/applied-controls?risk_scenarios={page.params.id}"
			fields={SCENARIO_CONTROL_FIELDS}
			columnStateKey="risk-scenario-extra-controls"
			extraFilters={extraControlsFilters}
			fieldComponents={{ eta: LateEtaCell }}
		>
			{#snippet quickFilters(filterValues)}
				{#if lateExtraControlsCount > 0}
					{@const filtering = filterValues.misses_target_treatment_date?.[0]?.value === 'true'}
					<div
						class="flex flex-wrap items-center gap-3 px-3 py-2 mb-2 rounded-md border border-warning-500/40 bg-warning-500/10"
					>
						<span class="text-sm font-semibold text-warning-700 dark:text-warning-500">
							<i class="fa-solid fa-triangle-exclamation mr-1"></i>
							{m.controlsEtaAfterTargetDate({ count: lateExtraControlsCount })}
						</span>
						<button
							type="button"
							class="btn btn-sm preset-tonal-surface"
							onclick={() =>
								(filterValues.misses_target_treatment_date = filtering ? [] : [{ value: 'true' }])}
						>
							<i class="fa-solid {filtering ? 'fa-xmark' : 'fa-filter'}"></i>
							{filtering ? m.showAllControls() : m.showLateControls()}
						</button>
					</div>
				{/if}
			{/snippet}
		</ModelTable>
	</div>
	<div class="card px-4 py-2 bg-surface-50-950 shadow-lg space-y-2">
		<div>
			<p class="text-sm font-semibold text-surface-400-600">{safeTranslate('qualifications')}</p>
			<p>
				<span class="font-semibold">
					{#each data.scenario.qualifications.sort( (a, b) => safeTranslate(a.str).localeCompare(safeTranslate(b.str)) ) as qualification, i}
						{#if i > 0},{/if}
						{safeTranslate(qualification.str) || m.undefined()}
					{/each}
				</span>
			</p>
		</div>
		<div>
			<p class="text-sm font-semibold text-surface-400-600">{m.strengthOfKnowledge()}</p>
			<p>
				{#if data.scenario.strength_of_knowledge.symbol}
					{data.scenario.strength_of_knowledge.symbol}
				{/if}
				<span class="font-semibold">
					{safeTranslate(data.scenario.strength_of_knowledge.name) || m.undefined()}
				</span>
			</p>
		</div>
		<div>
			<p class="text-sm font-semibold text-surface-400-600">{m.justification()}</p>
			<p class="">
				{#if data.scenario.justification}
					<p><MarkdownRenderer content={data.scenario.justification} /></p>
				{:else}
					<p class="text-surface-400-600 italic text-sm">{m.noJustification()}</p>
				{/if}
			</p>
		</div>
		{#if data.scenario.filtering_labels && data.scenario.filtering_labels.length > 0}
			<div>
				<p class="text-sm font-semibold text-surface-400-600">{m.labels()}</p>
				<div class="flex flex-wrap gap-2 mt-1">
					{#each data.scenario.filtering_labels as label}
						<Anchor href="/filtering-labels/{label.id}" class="anchor">
							<span class="badge preset-tonal-primary px-2 py-1 rounded text-xs">
								{label.str}
							</span>
						</Anchor>
					{/each}
				</div>
			</div>
		{/if}
	</div>
	{#if page.data?.featureflags?.comments}
		<CommentsPanel parentType="risk_scenario" parentId={data.scenario.id} />
	{/if}
</div>

{#if showRelations}
	{#await import('#lib/components/RelationsGraph/RelationsDrawer.svelte') then { default: RelationsDrawer }}
		<RelationsDrawer
			open={relationsOpen}
			urlModel="risk-scenarios"
			id={data.scenario.id}
			name={data.scenario.name ?? data.scenario.str ?? ''}
			onClose={() => (relationsOpen = false)}
		/>
	{/await}
{/if}
