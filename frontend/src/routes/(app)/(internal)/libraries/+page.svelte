<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import ModelTable from '#lib/components/ModelTable/ModelTable.svelte';
	import UploadLibraryModal from '#lib/components/Modals/UploadLibraryModal.svelte';
	import {
		getModalStore,
		type ModalStore,
		type ModalComponent,
		type ModalSettings
	} from '#lib/components/Modals/stores.js';

	import { safeTranslate } from '#lib/utils/i18n.js';
	import { navData } from '#lib/components/SideBar/navData.js';

	let { data } = $props();

	const modalStore: ModalStore = getModalStore();

	function modalCreateForm(): void {
		let modalComponent: ModalComponent = {
			ref: UploadLibraryModal
		};
		let modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			title: safeTranslate('addYourLibrary')
		};
		modalStore.trigger(modal);
	}

	// Get an icon from the sidebar (directly with data from navData.ts file)
	function findIconInSidebar(sectionName: string, itemName: string, fallback: string): string {
		return (
			navData.items
				.find((section) => section.name === sectionName)
				?.items?.find((item) => item.name === itemName)?.fa_icon ?? fallback
		);
	}

	type FilterConfig = {
		type: 'string' | 'boolean';
		field: string;
		icon: string;
		label: string;
	};

	const filterConfiguration: Record<string, FilterConfig> = {
		frameworks: {
			type: 'string',
			field: 'object_type',
			icon: findIconInSidebar('catalog', 'frameworks', 'fa-book-open'),
			label: m.frameworks()
		},
		reference_controls: {
			type: 'string',
			field: 'object_type',
			icon: findIconInSidebar('catalog', 'referenceControls', 'fa-shield-halved'),
			label: m.referenceControls()
		},
		risk_matrices: {
			type: 'string',
			field: 'object_type',
			icon: findIconInSidebar('catalog', 'riskMatrices', 'fa-table-cells'),
			label: m.riskMatrices()
		},
		threats: {
			type: 'string',
			field: 'object_type',
			icon: findIconInSidebar('catalog', 'threats', 'fa-triangle-exclamation'),
			label: m.threats()
		},
		ttp_catalogs: {
			type: 'string',
			field: 'object_type',
			icon: findIconInSidebar('catalog', 'ttpCatalogs', 'fa-crosshairs'),
			label: m.ttpCatalogs()
		},
		metric_definitions: {
			type: 'string',
			field: 'object_type',
			icon: findIconInSidebar('metrology', 'metricDefinitions', 'fa-chart-line'),
			label: m.metricDefinitions()
		},
		requirement_mapping_sets: {
			type: 'string',
			field: 'object_type',
			icon: findIconInSidebar('catalog', 'requirementMappingSets', 'fa-diagram-project'),
			label: m.requirementMappingSets()
		},
		workflows: {
			type: 'string',
			field: 'object_type',
			icon: findIconInSidebar('projectManagement', 'workflows', 'fa-diagram-project'),
			label: m.workflows()
		},
		quick_forms: {
			type: 'string',
			field: 'object_type',
			icon: findIconInSidebar('catalog', 'quickForms', 'fa-clipboard-question'),
			label: m.quickForms()
		},
		preset: {
			type: 'string',
			field: 'object_type',
			icon: findIconInSidebar('overview', 'presets', 'fa-solid fa-rocket'),
			label: m.journeys()
		},
		is_update: {
			type: 'boolean',
			field: 'is_update',
			icon: 'fa-arrows-rotate',
			label: m.updateAvailable()
		}
	};

	const filterTypes = Object.keys(filterConfiguration);

	// Read straight from the table's filters, so a button can never disagree with
	// them; no state of our own to keep in sync.
	function isSelected(filterValues: Record<string, any>, key: string): boolean {
		const config = filterConfiguration[key];
		const values: { value: string }[] = filterValues[config.field] ?? [];
		return values.some((f) => f.value === (config.type === 'boolean' ? 'true' : key));
	}
</script>

<div class="card bg-surface-50-950 py-2 shadow-sm">
	<ModelTable
		source={data.storedLibrariesTable}
		URLModel="stored-libraries"
		deleteForm={data.deleteForm}
	>
		{#snippet quickFilters(filterValues, form, invalidateTable)}
			<div
				class="flex flex-wrap gap-2 p-3 bg-surface-50-950 rounded-lg border border-surface-200-800"
			>
				{#each filterTypes as key}
					{@const config = filterConfiguration[key]}
					{@const selected = isSelected(filterValues, key)}

					<button
						class="group relative px-4 py-2.5 rounded-lg font-medium text-sm transition-colors duration-200 shadow-sm hover:shadow-md
                        {selected
							? 'bg-gradient-to-r from-primary-500 to-primary-600 text-white'
							: `bg-surface-50-950 text-surface-700-300 border-2 border-surface-300-700 hover:border-primary-500 hover:bg-primary-50 dark:hover:bg-primary-950`}"
						onclick={() => {
							if (config.type === 'string') {
								const filterValue = filterValues[config.field] ?? [];
								const currentValues = new Set(filterValue.map((obj) => obj.value));

								if (currentValues.has(key)) {
									currentValues.delete(key);
								} else {
									currentValues.add(key);
								}

								const newValues = Array.from(currentValues);
								filterValues[config.field] = newValues.map((v) => ({ value: v }));
							} else if (config.type === 'boolean') {
								filterValues[config.field] = selected ? [] : [{ value: 'true' }];
							}
						}}
					>
						<span class="flex items-center gap-2">
							<i class="fa-solid {config.icon}"></i>
							<span class="font-semibold">{config.label}</span>
							{#if selected}
								<svg class="h-4 w-4 ms-1" fill="currentColor" viewBox="0 0 20 20">
									<path
										fill-rule="evenodd"
										d="M4.293 4.293a1 1 0 011.414 0L10 8.586l4.293-4.293a1 1 0 111.414 1.414L11.414 10l4.293 4.293a1 1 0 01-1.414 1.414L10 11.414l-4.293 4.293a1 1 0 01-1.414-1.414L8.586 10 4.293 5.707a1 1 0 010-1.414z"
										clip-rule="evenodd"
									/>
								</svg>
							{/if}
						</span>
					</button>
				{/each}
			</div>
		{/snippet}
		{#snippet addButton()}
			<div>
				<span class="inline-flex overflow-hidden rounded-md border bg-surface-50-950 shadow-xs">
					<button
						class="inline-block p-3 btn-mini-primary w-12 focus:relative"
						data-testid="add-button"
						title={m.addYourLibrary()}
						onclick={modalCreateForm}
						><i class="fa-solid fa-file-circle-plus"></i>
					</button>
				</span>
			</div>
		{/snippet}
	</ModelTable>
</div>
