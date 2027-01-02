<script lang="ts">
	import type { SuperForm } from 'sveltekit-superforms';
	import type { ModelInfo, CacheLock } from '#lib/utils/types.js';
	import AutocompleteSelect from '#lib/components/Forms/AutocompleteSelect.svelte';
	import { m } from '#paraglide/messages.js';
	import MarkdownField from '#lib/components/Forms/MarkdownField.svelte';
	import Checkbox from '../Checkbox.svelte';
	import RadioGroup from '../RadioGroup.svelte';
	import EbiosLevelDescription from '../EbiosLevelDescription.svelte';
	import { type ModalComponent, type ModalSettings } from '#lib/components/Modals/stores.js';
	import CreateModal from '#lib/components/Modals/CreateModal.svelte';
	import { page } from '$app/state';
	import { safeTranslate } from '#lib/utils/i18n.js';

	interface Props {
		form: SuperForm<Record<string, any>>;
		model: ModelInfo;
		cacheLocks?: Record<string, CacheLock>;
		formDataCache?: Record<string, any>;
		initialData?: Record<string, any>;
		context?: 'create' | 'edit';
	}

	let {
		form,
		model,
		cacheLocks = {},
		formDataCache = $bindable({}),
		initialData = {},
		context = 'create'
	}: Props = $props();

	const formData = form.form;

	// const modalStore = getModalStore();

	function modalMeasureCreateForm(): void {
		const measureModel = page.data.measureModel;
		const modalComponent: ModalComponent = {
			ref: CreateModal,
			props: {
				form: page.data.measureCreateForm,
				formAction: '?/createAppliedControl',
				model: measureModel,
				debug: false
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			// Data
			title: safeTranslate('add-' + measureModel.localName)
		};
		// modalStore.trigger(modal);
	}

	const activityBackground = context === 'edit' ? 'bg-surface-50-950' : 'bg-surface-100-900';
	const activeActivity: string = page.url.searchParams.get('activity') || '';

	const getCriticality = (
		dependency: number,
		penetration: number,
		maturity: number,
		trust: number
	) => {
		if (maturity === 0 || trust === 0) return 0;
		return ((dependency * penetration) / (maturity * trust)).toFixed(2).replace(/\.?0+$/, '');
	};

	let currentCriticality = $derived(
		getCriticality(
			$formData.current_dependency,
			$formData.current_penetration,
			$formData.current_maturity,
			$formData.current_trust
		)
	);

	let residualCriticality = $derived(
		getCriticality(
			$formData.residual_dependency,
			$formData.residual_penetration,
			$formData.residual_maturity,
			$formData.residual_trust
		)
	);

	// Track selected entity option from autocomplete (with all fields included)
	let selectedEntityOption: any[] = $state([]);

	// Auto-fill current assessment fields when entity is selected
	$effect(() => {
		if (context === 'create' && selectedEntityOption.length > 0) {
			const entity = selectedEntityOption[0];
			// Only auto-fill if we have default values from the entity
			if (entity.default_dependency !== undefined) {
				// Update form data - RadioGroup will react to these changes now
				$formData.current_dependency = entity.default_dependency ?? 0;
				$formData.current_penetration = entity.default_penetration ?? 0;
				$formData.current_maturity = entity.default_maturity ?? 1;
				$formData.current_trust = entity.default_trust ?? 1;
			}
		}
	});
</script>

<div
	class="relative p-2 space-y-2 rounded-container {activeActivity === 'one'
		? 'border-2 border-primary-500'
		: 'border-2 border-surface-300-700 border-dashed'}"
>
	<p
		class="absolute -top-3 {activityBackground} font-bold {activeActivity === 'one'
			? 'text-primary-500'
			: 'text-surface-600-400'}"
	>
		{m.activityOne()}
	</p>
	<div class="flex flex-wrap items-center gap-4">
		<div>
			<span class="flex flex-row space-x-4">
				<AutocompleteSelect
					{form}
					optionsEndpoint="entities"
					optionsExtraFields={[['folder', 'str']]}
					field="entity"
					cacheLock={cacheLocks['entity']}
					bind:cachedValue={formDataCache['entity']}
					bind:cachedOptions={selectedEntityOption}
					label={m.entity()}
					hidden={initialData.entity}
					helpText={m.stakeholderEntityHelpText()}
					includeAllOptionFields={true}
					optionsInfoFields={{
						fields: [
							{
								field: 'relationship',
								display: (relationships) => {
									if (!relationships || relationships.length === 0) return '';
									return relationships.map((r) => safeTranslate(r.str || r.name || r)).join(' | ');
								}
							}
						],
						position: 'suffix',
						separator: ' | ',
						classes: 'text-xs text-surface-500'
					}}
				/>
				<AutocompleteSelect
					{form}
					optionsEndpoint="terminologies"
					optionsDetailedUrlParameters={[
						['field_path', 'entity.relationship'],
						['is_visible', 'true']
					]}
					field="category"
					label={m.category()}
					cacheLock={cacheLocks['category']}
					bind:cachedValue={formDataCache['category']}
					helpText={m.stakeholderCategoryHelpText()}
				/>
			</span>

			<h4 class="h4 font-semibold self-start">{m.currentAssessment()}</h4>
			<div class="flex flex-row items-center space-x-4">
				<div class="flex flex-col space-y-4 w-fit items-center">
					<span class="flex flex-row items-center space-x-4">
						<div class="w-72 self-start">
							<RadioGroup
								{form}
								possibleOptions={[
									{ label: '0', value: 0 },
									{ label: '1', value: 1 },
									{ label: '2', value: 2 },
									{ label: '3', value: 3 },
									{ label: '4', value: 4 }
								]}
								label={m.dependency()}
								field="current_dependency"
								labelKey="label"
								key="value"
								cacheLock={cacheLocks['current_dependency']}
								bind:cachedValue={formDataCache['current_dependency']}
								helpText={m.dependencyHelpText()}
							/>
							<EbiosLevelDescription criterion="dependency" level={$formData.current_dependency} />
						</div>
						<i class="fa-solid fa-times"></i>
						<div class="w-72 self-start">
							<RadioGroup
								{form}
								possibleOptions={[
									{ label: '0', value: 0 },
									{ label: '1', value: 1 },
									{ label: '2', value: 2 },
									{ label: '3', value: 3 },
									{ label: '4', value: 4 }
								]}
								label={m.penetration()}
								field="current_penetration"
								labelKey="label"
								key="value"
								cacheLock={cacheLocks['current_penetration']}
								bind:cachedValue={formDataCache['current_penetration']}
								helpText={m.penetrationHelpText()}
							/>
							<EbiosLevelDescription
								criterion="penetration"
								level={$formData.current_penetration}
							/>
						</div>
					</span>

					<hr class="border-t-2! border-surface-900! self-stretch" />

					<span class="flex flex-row items-center space-x-4">
						<div class="w-72 self-start">
							<RadioGroup
								{form}
								possibleOptions={[
									{ label: '1', value: 1 },
									{ label: '2', value: 2 },
									{ label: '3', value: 3 },
									{ label: '4', value: 4 }
								]}
								label={m.maturity()}
								field="current_maturity"
								labelKey="label"
								key="value"
								cacheLock={cacheLocks['current_maturity']}
								bind:cachedValue={formDataCache['current_maturity']}
								helpText={m.maturityHelpText()}
							/>
							<EbiosLevelDescription criterion="maturity" level={$formData.current_maturity} />
						</div>
						<i class="fa-solid fa-times"></i>
						<div class="w-72 self-start">
							<RadioGroup
								{form}
								possibleOptions={[
									{ label: '1', value: 1 },
									{ label: '2', value: 2 },
									{ label: '3', value: 3 },
									{ label: '4', value: 4 }
								]}
								label={m.trust()}
								field="current_trust"
								labelKey="label"
								key="value"
								cacheLock={cacheLocks['current_trust']}
								bind:cachedValue={formDataCache['current_trust']}
								helpText={m.trustHelpText()}
							/>
							<EbiosLevelDescription criterion="trust" level={$formData.current_trust} />
						</div>
					</span>
				</div>
				<i class="fa-solid fa-equals"></i>
				<div class="flex flex-col mb-5">
					<label for="current_criticality" class="text-sm font-semibold">
						{m.criticality()}
					</label>
					<span class="chip text-base text-center px-4 py-1 rounded-base preset-filled">
						{currentCriticality}
					</span>
				</div>
			</div>
		</div>
		<div class="flex flex-col grow">
			<Checkbox
				{form}
				field="is_selected"
				label={m.selected()}
				helpText={m.stakeholderIsSelectedHelpText()}
			/>
			<MarkdownField
				{form}
				field="justification"
				label={m.justification()}
				cacheLock={cacheLocks['justification']}
				bind:cachedValue={formDataCache['justification']}
			/>
		</div>
	</div>
</div>

{#if context === 'edit'}
	<div
		class="relative p-2 space-y-2 rounded-container {activeActivity === 'three'
			? 'border-2 border-primary-500'
			: 'border-2 border-surface-300-700 border-dashed'}"
	>
		<p
			class="absolute -top-3 {activityBackground} font-bold {activeActivity === 'three'
				? 'text-primary-500'
				: 'text-surface-600-400'}"
		>
			{m.activityThree()}
		</p>
		<div class="flex flex-row space-x-2">
			<div class="w-full">
				<AutocompleteSelect
					multiple
					{form}
					optionsEndpoint="applied-controls"
					optionsExtraFields={[['folder', 'str']]}
					optionsInfoFields={{
						fields: [{ field: 'category', translate: true }],
						position: 'prefix'
					}}
					field="applied_controls"
					label={m.appliedControls()}
				/>
			</div>
			<div class="flex items-end">
				<button
					class="btn input h-11 w-11"
					aria-label={m.addAppliedControl()}
					onclick={modalMeasureCreateForm}
					type="button"
					><i class="fa-solid fa-plus text-sm"></i>
				</button>
			</div>
		</div>

		<h4 class="h4 font-semibold self-start">{m.targetAssessment()}</h4>
		<div class="flex flex-row items-center space-x-4">
			<div class="flex flex-col space-y-4 w-fit items-center">
				<span class="flex flex-row items-center space-x-4">
					<div class="w-72 self-start">
						<RadioGroup
							{form}
							possibleOptions={[
								{ label: '0', value: 0 },
								{ label: '1', value: 1 },
								{ label: '2', value: 2 },
								{ label: '3', value: 3 },
								{ label: '4', value: 4 }
							]}
							label={m.dependency()}
							field="residual_dependency"
							labelKey="label"
							key="value"
							cacheLock={cacheLocks['residual_dependency']}
							bind:cachedValue={formDataCache['residual_dependency']}
						/>
						<EbiosLevelDescription criterion="dependency" level={$formData.residual_dependency} />
					</div>
					<i class="fa-solid fa-times"></i>
					<div class="w-72 self-start">
						<RadioGroup
							{form}
							possibleOptions={[
								{ label: '0', value: 0 },
								{ label: '1', value: 1 },
								{ label: '2', value: 2 },
								{ label: '3', value: 3 },
								{ label: '4', value: 4 }
							]}
							label={m.penetration()}
							field="residual_penetration"
							labelKey="label"
							key="value"
							cacheLock={cacheLocks['residual_penetration']}
							bind:cachedValue={formDataCache['residual_penetration']}
						/>
						<EbiosLevelDescription criterion="penetration" level={$formData.residual_penetration} />
					</div>
				</span>

				<hr class="border-t-2! border-surface-900! self-stretch" />

				<span class="flex flex-row items-center space-x-4">
					<div class="w-72 self-start">
						<RadioGroup
							{form}
							possibleOptions={[
								{ label: '1', value: 1 },
								{ label: '2', value: 2 },
								{ label: '3', value: 3 },
								{ label: '4', value: 4 }
							]}
							label={m.maturity()}
							field="residual_maturity"
							labelKey="label"
							key="value"
							cacheLock={cacheLocks['residual_maturity']}
							bind:cachedValue={formDataCache['residual_maturity']}
						/>
						<EbiosLevelDescription criterion="maturity" level={$formData.residual_maturity} />
					</div>
					<i class="fa-solid fa-times"></i>
					<div class="w-72 self-start">
						<RadioGroup
							{form}
							possibleOptions={[
								{ label: '1', value: 1 },
								{ label: '2', value: 2 },
								{ label: '3', value: 3 },
								{ label: '4', value: 4 }
							]}
							label={m.trust()}
							field="residual_trust"
							labelKey="label"
							key="value"
							cacheLock={cacheLocks['residual_trust']}
							bind:cachedValue={formDataCache['residual_trust']}
						/>
						<EbiosLevelDescription criterion="trust" level={$formData.residual_trust} />
					</div>
				</span>
			</div>
			<i class="fa-solid fa-equals"></i>
			<div class="flex flex-col mb-5">
				<label for="residual_criticality" class="text-sm font-semibold">
					{m.criticality()}
				</label>
				<span class="chip text-base text-center px-4 py-1 rounded-base preset-filled">
					{residualCriticality}
				</span>
			</div>
		</div>
	</div>
{/if}
