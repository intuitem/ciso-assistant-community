<script lang="ts">
	import { isRtl } from '#lib/utils/direction.js';
	import { m } from '#paraglide/messages.js';
	import { getBuilderContext } from './builder-state';

	interface Props {
		open: boolean;
		onClose: () => void;
	}
	let { open = $bindable(), onClose }: Props = $props();

	const builder = getBuilderContext();
	const isQuickForm = builder.mode === 'quick_form';

	// Detect platform for modifier-key labels
	const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform);
	const cmdKey = isMac ? '⌘' : 'Ctrl';
	const altKey = isMac ? '⌥' : 'Alt';
	const shiftKey = isMac ? '⇧' : 'Shift';

	const groups = $derived([
		{
			// Quick-form pages are a flat list: indent, outdent and assessable
			// do nothing there, so they are not advertised.
			title: isQuickForm ? m.builderKbPageEditing() : m.builderKbOutlineEditing(),
			// The framework hint ("the highlighted node") holds for every shortcut in that
			// group; in quick-form mode "add at the end" is not relative to the selection.
			hint: isQuickForm ? null : m.builderKbOutlineEditingHint(),
			shortcuts: isQuickForm
				? [
						{ keys: [altKey, shiftKey, 'Enter'], label: m.builderAddPageBelow() },
						{ keys: [altKey, 'Enter'], label: m.builderKbAddPageAtEnd() }
					]
				: [
						{ keys: [altKey, isRtl() ? '←' : '→'], label: m.builderKbIndentNode() },
						{ keys: [altKey, isRtl() ? '→' : '←'], label: m.builderKbOutdentNode() },
						{ keys: [altKey, 'Enter'], label: m.builderKbAddChild() },
						{ keys: [altKey, shiftKey, 'Enter'], label: m.builderKbAddSiblingBelow() },
						{ keys: [cmdKey, '.'], label: m.builderKbToggleAssessable() }
					]
		},
		{
			title: m.builderKbBuilder(),
			hint: null,
			shortcuts: [
				{ keys: [cmdKey, 'S'], label: m.builderKbSaveDraft() },
				{ keys: ['?'], label: m.builderKbShowCheatsheet() },
				{ keys: ['Esc'], label: m.builderKbCloseDialog() }
			]
		}
	]);
</script>

{#if open}
	<!-- svelte-ignore a11y_click_events_have_key_events -->
	<!-- svelte-ignore a11y_no_static_element_interactions -->
	<div
		class="fixed inset-0 z-50 flex items-center justify-center bg-black/40"
		role="dialog"
		aria-modal="true"
		aria-labelledby="keyboard-help-title"
		onclick={onClose}
		onkeydown={(e) => e.key === 'Escape' && onClose()}
	>
		<div
			class="bg-surface-50-950 rounded-xl shadow-2xl max-w-md w-full mx-4 overflow-hidden"
			onclick={(e) => e.stopPropagation()}
			role="document"
		>
			<div class="px-5 py-4 border-b border-surface-200-800 flex items-center justify-between">
				<h3 id="keyboard-help-title" class="text-lg font-semibold text-surface-900-100">
					{m.builderKeyboardShortcuts()}
				</h3>
				<button
					type="button"
					class="text-surface-500 hover:text-surface-600-400 transition-colors"
					aria-label={m.close()}
					onclick={onClose}
				>
					<i class="fa-solid fa-xmark"></i>
				</button>
			</div>

			<div class="px-5 py-4 space-y-5 text-sm">
				{#each groups as g}
					<div>
						<div class="flex items-baseline justify-between mb-2">
							<h4 class="text-[11px] font-semibold uppercase tracking-wider text-surface-600-400">
								{g.title}
							</h4>
							{#if g.hint}
								<span class="text-[11px] text-surface-500">{g.hint}</span>
							{/if}
						</div>
						<dl class="space-y-2">
							{#each g.shortcuts as s}
								<div class="flex items-center justify-between gap-6">
									<dt class="text-surface-600-400">{s.label}</dt>
									<dd class="flex items-center gap-1 shrink-0">
										{#each s.keys as k, i}
											{#if i > 0}
												<span class="text-surface-300-700 text-xs">+</span>
											{/if}
											<kbd
												class="inline-flex items-center justify-center min-w-[1.75rem] px-1.5 py-0.5 text-xs font-mono font-medium text-surface-700-300 bg-surface-100-900 border border-surface-200-800 rounded"
											>
												{k}
											</kbd>
										{/each}
									</dd>
								</div>
							{/each}
						</dl>
					</div>
				{/each}
			</div>
		</div>
	</div>
{/if}
