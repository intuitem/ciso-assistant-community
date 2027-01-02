<script lang="ts">
	import ModelTable from '#lib/components/ModelTable/ModelTable.svelte';
	import type { PageData } from './$types';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import CreateModal from '#lib/components/Modals/CreateModal.svelte';
	import { page } from '$app/state';
	import {
		getModalStore,
		type ModalComponent,
		type ModalSettings,
		type ModalStore
	} from '#lib/components/Modals/stores.js';
	import { getToastStore } from '#lib/components/Toast/stores.js';

	const modalStore: ModalStore = getModalStore();
	const toastStore = getToastStore();

	interface Props {
		data: PageData;
	}

	let { data }: Props = $props();

	const URLModel = data.URLModel;

	// Check if we should auto-sync on page load
	$effect(() => {
		if (data.riskAssessmentToSync) {
			// Auto-trigger sync for the specific risk assessment
			syncRiskAssessment(data.riskAssessmentToSync.id);
			// Clean URL
			window.history.replaceState({}, '', window.location.pathname);
		}
	});

	function modalCreateForm(): void {
		let modalComponent: ModalComponent = {
			ref: CreateModal,
			props: {
				form: data.createForm,
				model: data.model
			}
		};
		let modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			// Data
			title: safeTranslate('add-' + data.model.localName)
		};
		modalStore.trigger(modal);
	}

	async function syncRiskAssessment(riskAssessmentId: string) {
		try {
			const formData = new FormData();
			formData.append('risk_assessment_id', riskAssessmentId);

			const response = await fetch('?/sync', {
				method: 'POST',
				body: formData
			});

			const result = await response.json();
			console.log('Sync response:', result); // Debug log

			// SvelteKit wraps action responses in a specific structure
			if (result.type === 'success' || result.data?.success) {
				const actionData = result.data || result;
				toastStore.trigger({
					message: actionData.message || 'Synchronization complete',
					background: 'preset-filled-success-500',
					timeout: 5000
				});
				// Redirect to the risk assessment
				setTimeout(() => {
					window.location.href = `/risk-assessments/${riskAssessmentId}`;
				}, 1000);
			} else {
				const actionData = result.data || result;
				toastStore.trigger({
					message: actionData.message || 'Synchronization failed',
					background: 'preset-filled-error-500',
					timeout: 5000
				});
			}
		} catch (error) {
			console.error('Sync error:', error);
			toastStore.trigger({
				message: 'An error occurred during synchronization',
				background: 'preset-filled-error-500',
				timeout: 5000
			});
		}
	}
</script>

<ModelTable
	onEmptyAdd={modalCreateForm}
	source={data.table}
	deleteForm={data.deleteForm}
	{URLModel}
	baseEndpoint="/risk-assessments/?ebios_rm_study={page.params.id}"
>
	{#snippet addButton()}
		<!-- Create new button -->
		<span class="inline-flex overflow-hidden rounded-md border bg-surface-50-950 shadow-xs">
			<button
				class="inline-block p-3 btn-mini-primary w-12 focus:relative"
				data-testid="add-button"
				title={safeTranslate('add-' + data.model.localName)}
				onclick={modalCreateForm}
			>
				<i class="fa-solid fa-file-circle-plus"></i>
			</button>
		</span>
	{/snippet}
</ModelTable>
