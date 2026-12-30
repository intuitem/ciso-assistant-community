<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import { refreshAll } from '$app/navigation';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import {
		getModalStore,
		type ModalStore,
		type ModalComponent,
		type ModalSettings
	} from '#lib/components/Modals/stores.js';
	import BatchActionModal from '#lib/components/Modals/BatchActionModal.svelte';
	import { applyUnreadCount } from '#lib/utils/stores.js';
	import MergeAppliedControlsModal from '#lib/components/Modals/MergeAppliedControlsModal.svelte';
	import MergeLabelsModal from '#lib/components/Modals/MergeLabelsModal.svelte';
	import ComposeMetricModal from '#lib/components/Modals/ComposeMetricModal.svelte';
	import BatchMoveFoldersModal from '#lib/components/Modals/BatchMoveFoldersModal.svelte';
	import type { BatchActionConfig, TableBatchAction } from '#lib/utils/table.js';
	import type { urlModel } from '#lib/utils/types.js';
	import type { DataHandler } from '@vincjo/datatables/remote';
	import { get } from 'svelte/store';

	interface Props {
		selectedIds: Set<string>;
		actions: TableBatchAction[];
		URLModel: urlModel;
		handler: DataHandler;
		onClearSelection: () => void;
	}

	let { selectedIds, actions, URLModel, handler, onClearSelection }: Props = $props();

	const modalStore: ModalStore = getModalStore();
	const toastStore = getToastStore();

	let openGroupIndex: number | null = $state(null);

	function toggleGroup(index: number) {
		openGroupIndex = openGroupIndex === index ? null : index;
	}

	function closeGroup() {
		openGroupIndex = null;
	}

	function triggerAction(action: TableBatchAction) {
		closeGroup();
		const count = selectedIds.size;
		const ids = [...selectedIds];

		if (action.type === 'parent_action') {
			// Parent mutation: the selection parameterizes an edit of the parent
			// object (endpoint resolved by the embedding view). One operation, one
			// {count} response — a light count-confirm is enough, unlike deletes.
			const endpoint = action.endpoint;
			if (!endpoint) return;
			modalStore.trigger({
				type: 'confirm',
				title: safeTranslate(action.label),
				body: safeTranslate(action.confirmMessage ?? 'confirmRemoveSelected', { count }),
				buttonTextConfirm: safeTranslate(action.label),
				response: async (confirmed: boolean) => {
					if (!confirmed) return;
					try {
						const res = await fetch(endpoint, {
							method: 'POST',
							headers: { 'Content-Type': 'application/json' },
							body: JSON.stringify({ [action.payloadField]: ids })
						});
						if (!res.ok) {
							const body = await res.json().catch(() => ({}));
							toastStore.trigger({
								message:
									typeof body?.error === 'string' ? safeTranslate(body.error) : m.anErrorOccurred(),
								background: 'preset-filled-error-500'
							});
							return;
						}
						toastStore.trigger({
							message: safeTranslate(action.successMessage ?? 'saved'),
							background: 'preset-filled-success-500'
						});
						handler.invalidate();
						await refreshAll();
						onClearSelection();
					} catch (e) {
						console.error('Parent batch action failed', e);
						toastStore.trigger({
							message: m.anErrorOccurred(),
							background: 'preset-filled-error-500'
						});
					}
				}
			});
			return;
		}

		if (action.type === 'compose') {
			if (action.maxSelection !== undefined && count > action.maxSelection) {
				toastStore.trigger({
					message: m.composeMaxSelection({ n: action.maxSelection }),
					background: 'preset-filled-warning-500'
				});
				return;
			}
			modalStore.trigger({
				type: 'component',
				component: { ref: ComposeMetricModal, props: { instanceIds: ids } }
			});
			return;
		}

		if (action.type === 'merge') {
			const minSel = action.minSelection ?? 2;
			const maxSel = action.maxSelection;
			if (count < minSel) {
				toastStore.trigger({
					message: m.mergeMinSelection({ n: minSel }),
					background: 'preset-filled-warning-500'
				});
				return;
			}
			if (maxSel !== undefined && count > maxSel) {
				toastStore.trigger({
					message: m.mergeMaxSelection({ n: maxSel }),
					background: 'preset-filled-warning-500'
				});
				return;
			}
			if (URLModel === 'filtering-labels') {
				modalStore.trigger({
					type: 'component',
					component: {
						ref: MergeLabelsModal,
						props: {
							labels: get(handler.getRows())
								.map((r: any) => r.meta)
								.filter((row: any) => selectedIds.has(row?.id)),
							handler,
							onClearSelection
						}
					}
				});
				return;
			}
			const modal: ModalSettings = {
				type: 'component',
				component: {
					ref: MergeAppliedControlsModal,
					props: {
						sourceIds: ids,
						URLModel,
						handler,
						onClearSelection
					}
				},
				title: m.mergeAppliedControls()
			};
			modalStore.trigger(modal);
			return;
		}

		const onConfirm = async (value?: string | string[]) => {
			try {
				const res = await fetch(`/${URLModel}/batch-action`, {
					method: 'POST',
					headers: { 'Content-Type': 'application/json' },
					body: JSON.stringify({
						action: action.type,
						ids,
						field: action.field ?? null,
						value: value ?? null
					})
				});

				if (!res.ok) {
					toastStore.trigger({
						message: m.batchActionAllFailed({ count }),
						background: 'preset-filled-error-500'
					});
					return;
				}

				const result = await res.json();
				// Any endpoint reporting an unread count updates the badge.
				applyUnreadCount(result);
				const succeededCount = result.succeeded?.length ?? 0;
				const failedCount = result.failed?.length ?? 0;

				if (failedCount === 0) {
					toastStore.trigger({
						message: m.batchActionSuccess({ count: succeededCount }),
						background: 'preset-filled-success-500'
					});
				} else if (succeededCount === 0) {
					toastStore.trigger({
						message: m.batchActionAllFailed({ count: failedCount }),
						background: 'preset-filled-error-500'
					});
				} else {
					toastStore.trigger({
						message: m.batchActionPartialSuccess({
							succeeded: succeededCount,
							failed: failedCount
						}),
						background: 'preset-filled-warning-500'
					});
				}

				handler.invalidate();
				await refreshAll();
				onClearSelection();
			} catch (e) {
				console.error('Batch action failed', e);
				toastStore.trigger({
					message: m.batchActionAllFailed({ count }),
					background: 'preset-filled-error-500'
				});
			}
		};

		const modalComponent: ModalComponent = action.moveFolders
			? { ref: BatchMoveFoldersModal, props: { ids, onConfirm } }
			: {
					ref: BatchActionModal,
					props: {
						actionType: action.type,
						count,
						optionsEndpoint: action.optionsEndpoint,
						enableDoubleDash: action.enableDoubleDash ?? false,
						multiSelect: action.multiSelect ?? false,
						inputType: action.inputType,
						confirmMessage: action.confirmMessage,
						fixedValue: action.value,
						onConfirm
					}
				};

		const title = action.type === 'delete' ? m.delete() : safeTranslate(action.label);

		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			title
		};

		modalStore.trigger(modal);
	}
</script>

<div class="flex flex-wrap justify-between items-center gap-2 w-full h-full">
	<div class="flex items-center gap-3">
		<span class="text-sm font-medium text-surface-700-300">
			{m.itemsSelected({ count: selectedIds.size })}
		</span>
		<button
			type="button"
			class="text-sm text-primary-600 hover:text-primary-800-200 underline compact:min-h-11"
			onclick={onClearSelection}
		>
			{m.clearSelection()}
		</button>
	</div>
	<div class="flex flex-wrap gap-2 items-center">
		{#each actions as action, index}
			{#if action.type === 'group' && action.children}
				<div class="relative">
					<button
						type="button"
						class="btn text-sm preset-tonal-primary hover:ring-2 hover:ring-primary-500 compact:min-h-11"
						onclick={() => toggleGroup(index)}
					>
						<i class={action.icon}></i>
						<span>{safeTranslate(action.label)}</span>
						<i class="fa-solid fa-chevron-down text-xs ml-1"></i>
					</button>
					{#if openGroupIndex === index}
						<div
							class="absolute right-0 top-full mt-1 bg-surface-50-950 border border-surface-200-800 rounded shadow-lg z-50 min-w-max compact:max-w-[calc(100vw-2rem)]"
						>
							{#each action.children as child}
								<button
									type="button"
									class="flex items-center gap-2 w-full px-4 py-2 compact:min-h-11 text-sm text-surface-700-300 hover:bg-surface-100-900"
									onclick={() => triggerAction(child)}
								>
									<i class={child.icon}></i>
									<span>{safeTranslate(child.label)}</span>
								</button>
							{/each}
						</div>
					{/if}
				</div>
			{:else}
				<button
					type="button"
					class="btn text-sm compact:min-h-11 {action.type === 'delete' ||
					action.type === 'parent_action'
						? 'preset-tonal-error hover:ring-2 hover:ring-error-500'
						: 'preset-tonal-primary hover:ring-2 hover:ring-primary-500'}"
					onclick={() => triggerAction(action)}
				>
					<i class={action.icon}></i>
					<span>{safeTranslate(action.label)}</span>
				</button>
			{/if}
		{/each}
	</div>
</div>
