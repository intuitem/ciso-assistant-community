<script lang="ts">
	import { getModalStore, type ModalStore } from './stores';
	import { m } from '#paraglide/messages.js';

	interface Action {
		label: string;
		action: () => boolean | Promise<boolean>;
		async: boolean;
		classes?: string;
		btnIcon?: string;
		description?: string;
		testId: string;
	}

	interface Props {
		/** Exposes parent props to this component. */
		parent: any;
		actions: Action[];
		/** Given when the window opened by itself: saves whether it may do so again. */
		setDismissed?: (dismissed: boolean) => void;
	}

	let { parent, actions, setDismissed }: Props = $props();

	const modalStore: ModalStore = getModalStore();

	let loadingAction: number | null = $state(null);

	async function handleAction(action: Action, index: number, event: MouseEvent) {
		if (loadingAction !== null) return;
		if (action.async) {
			loadingAction = index;
		}
		try {
			const result = await action.action();
			if (result) parent.onConfirm(event);
		} finally {
			loadingAction = null;
		}
	}
</script>

{#if $modalStore[0]}
	<div
		class="relative overflow-hidden rounded-2xl bg-surface-50-950 shadow-2xl"
		style="width: min(540px, 92vw);"
	>
		<!-- Decorative top band -->
		<div class="h-2 bg-gradient-to-r from-violet-500 via-fuchsia-500 to-amber-400"></div>

		<div class="px-8 pt-8 pb-6">
			<!-- Header area -->
			<div class="flex items-start gap-4 mb-6">
				<div
					class="flex-shrink-0 w-12 h-12 rounded-xl bg-gradient-to-br from-violet-500 to-fuchsia-500 flex items-center justify-center shadow-lg"
				>
					<i class="fa-solid fa-shield-halved text-white text-xl"></i>
				</div>
				<div class="min-w-0">
					<h2 class="text-xl font-bold text-surface-900-100 leading-tight">
						{$modalStore[0].title ?? m.firstTimeLoginModalTitle()}
					</h2>
					<p class="text-sm text-surface-600-400 mt-1">
						{m.firstTimeLoginModalDescription()}
					</p>
				</div>
			</div>

			<!-- Action cards -->
			<div class="space-y-3">
				{#each actions as action, i}
					{@const isPreset = i === 0}
					{@const isLoading = loadingAction === i}
					<button
						data-testid={action.testId}
						onclick={(e) => handleAction(action, i, e)}
						disabled={loadingAction !== null}
						class="group w-full text-left rounded-xl border-2 p-4 transition-all duration-200
							{isPreset
							? 'border-violet-200 bg-gradient-to-r from-violet-50 to-fuchsia-50 hover:border-violet-400 hover:shadow-md hover:shadow-violet-100 dark:border-violet-500/30 dark:from-violet-500/15 dark:to-fuchsia-500/15 dark:hover:border-violet-400/60 dark:hover:shadow-violet-900/30'
							: 'border-gray-150 bg-surface-50-950 hover:border-surface-300-700 hover:bg-surface-50-950'}
							{loadingAction !== null && !isLoading ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'}"
					>
						<div class="flex items-center gap-4">
							<div
								class="flex-shrink-0 w-10 h-10 rounded-lg flex items-center justify-center transition-transform duration-200 group-hover:scale-110
								{isPreset
									? 'bg-gradient-to-br from-violet-500 to-fuchsia-500 text-white shadow-md'
									: i === 1
										? 'bg-amber-100 text-amber-600'
										: 'bg-surface-100-900 text-surface-600-400'}"
							>
								{#if isLoading}
									<i class="fa-solid fa-spinner fa-spin text-lg"></i>
								{:else if action.btnIcon}
									<i class="fa-solid {action.btnIcon} text-lg"></i>
								{/if}
							</div>
							<div class="flex-1 min-w-0">
								<div
									class="font-semibold text-sm leading-tight
									{isPreset ? 'text-violet-900 dark:text-violet-200' : 'text-surface-800-200'}"
								>
									{action.label}
								</div>
								{#if action.description}
									<div class="text-xs text-surface-600-400 mt-0.5 leading-relaxed">
										{action.description}
									</div>
								{/if}
							</div>
							<i
								class="fa-solid fa-chevron-right text-xs transition-transform duration-200 group-hover:translate-x-0.5 rtl:group-hover:-translate-x-0.5
								{isPreset ? 'text-violet-400' : 'text-gray-300'}"
							></i>
						</div>
						{#if isPreset}
							<div class="mt-2 ml-14">
								<span
									class="inline-block text-[10px] font-semibold tracking-wide uppercase text-violet-500 dark:text-violet-300 bg-violet-100 dark:bg-violet-500/15 px-2 py-0.5 rounded-full"
								>
									{m.recommended()}
								</span>
							</div>
						{/if}
					</button>
				{/each}
			</div>
		</div>

		<!-- Footer -->
		<div class="px-8 pb-6 pt-2 flex items-center justify-between gap-4">
			{#if setDismissed}
				<label class="flex items-center gap-2 text-sm text-surface-600-400 cursor-pointer">
					<input
						type="checkbox"
						class="checkbox"
						data-testid="first-login-dismiss"
						onchange={(e) => setDismissed(e.currentTarget.checked)}
					/>
					{m.dontShowAgain()}
				</label>
			{/if}
			<button
				onclick={parent.onClose}
				class="ms-auto text-sm text-surface-500 hover:text-surface-600-400 transition-colors cursor-pointer"
			>
				{m.skipForNow()}
			</button>
		</div>
	</div>
{/if}
