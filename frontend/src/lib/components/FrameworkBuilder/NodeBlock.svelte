<script lang="ts">
	import {
		getBuilderContext,
		getTranslation,
		withTranslation,
		type BuilderNode
	} from './builder-state';
	import { setFocusedNode } from './keyboard';
	import { createCopyHandler, createHandleGatedDragHandlers } from './builder-utils.svelte';
	import { getCardCollapsedContext } from './collapse-state';
	import ConfirmAction from './ConfirmAction.svelte';
	import QuestionEditor from './QuestionEditor.svelte';
	import CelInput from './CelInput.svelte';
	import { getCelCatalogContext } from './cel-complete';
	import MarkdownRenderer from '#lib/components/MarkdownRenderer.svelte';
	import AddNodeMenu from './AddNodeMenu.svelte';
	import ReferentialLinks from './ReferentialLinks.svelte';
	import { m } from '#paraglide/messages.js';

	interface Props {
		node: BuilderNode;
		parentId?: string | null;
		indexWithinParent?: number;
	}

	let { node, parentId = null, indexWithinParent = 0 }: Props = $props();

	const builder = getBuilderContext();
	const isQuickForm = builder.mode === 'quick_form';
	const {
		framework: frameworkStore,
		errors: errorsStore,
		activeLanguage: activeLanguageStore
	} = builder;
	const urnCopy = createCopyHandler();
	const celCatalog = getCelCatalogContext();

	// --- Splash-specific state (only used when display_mode === 'splash') ---
	let splashMode: 'edit' | 'preview' = $state('edit');
	let textareaEl: HTMLTextAreaElement | undefined = $state();
	let splashDescription = $state(node.node.description ?? '');
	let splashTransDescription = $state('');

	$effect(() => {
		splashDescription = node.node.description ?? '';
	});

	$effect(() => {
		const lang = $activeLanguageStore;
		if (lang) {
			splashTransDescription = getTranslation(node.node.translations, lang, 'description');
		}
	});

	// Depth-based color accents for the card's left border
	const depthColors = [
		'border-l-blue-400',
		'border-l-violet-400',
		'border-l-amber-400',
		'border-l-emerald-400'
	];
	const depthColor = $derived(depthColors[node.depth % depthColors.length]);

	// Drag state for direct children
	const childDrag = createHandleGatedDragHandlers((from, to) =>
		builder.reorderNodes(node.node.id, from, to)
	);
	// Drag state for questions under this node
	const questionDrag = createHandleGatedDragHandlers((from, to) =>
		builder.reorderQuestions(node.node.id, from, to)
	);

	async function saveField(field: string, value: unknown) {
		await builder.updateNode(node.node.id, { [field]: value });
	}

	async function saveDescription() {
		await builder.updateNode(node.node.id, { description: splashDescription || null });
	}

	async function saveTransDescription() {
		const lang = $activeLanguageStore;
		if (!lang) return;
		await builder.updateNode(node.node.id, {
			translations: withTranslation(
				node.node.translations,
				lang,
				'description',
				splashTransDescription
			)
		});
	}

	const allQuestions = $derived(node.questions.map((q) => q.question));
	let nameLength = $derived((node.node.name ?? '').length);

	// Status line text
	const statusLine = $derived.by(() => {
		if (isQuickForm) return m.builderPageStatus({ count: node.questions.length });
		if (node.node.display_mode === 'splash') return m.builderSplashScreenStatus();
		const childCount = node.children.length;
		if (node.node.assessable && childCount > 0) {
			return m.builderAssessableWithChildren({ count: childCount });
		}
		if (node.node.assessable) return m.builderAssessableLeaf();
		if (childCount > 0) {
			return m.builderGroupWithChildren({ count: childCount });
		}
		return m.builderEmptyNode();
	});

	// ===== Markdown editor helpers (ported from SplashScreenBlock.svelte) =====

	function insertAtCursor(text: string) {
		if (!textareaEl) {
			splashDescription += '\n' + text;
			return;
		}
		const start = textareaEl.selectionStart;
		const end = textareaEl.selectionEnd;
		splashDescription =
			splashDescription.substring(0, start) + text + splashDescription.substring(end);
		const newPos = start + text.length;
		requestAnimationFrame(() => {
			textareaEl?.setSelectionRange(newPos, newPos);
			textareaEl?.focus();
		});
	}

	function wrapSelection(before: string, after: string) {
		if (!textareaEl) return;
		const start = textareaEl.selectionStart;
		const end = textareaEl.selectionEnd;
		const selected = splashDescription.substring(start, end);
		const placeholder = selected || 'text';
		const replacement = before + placeholder + after;
		splashDescription =
			splashDescription.substring(0, start) + replacement + splashDescription.substring(end);
		requestAnimationFrame(() => {
			if (selected) {
				textareaEl?.setSelectionRange(
					start + before.length,
					start + before.length + selected.length
				);
			} else {
				textareaEl?.setSelectionRange(
					start + before.length,
					start + before.length + placeholder.length
				);
			}
			textareaEl?.focus();
		});
	}

	function insertLinePrefix(prefix: string) {
		if (!textareaEl) return;
		const start = textareaEl.selectionStart;
		const lineStart = splashDescription.lastIndexOf('\n', start - 1) + 1;
		splashDescription =
			splashDescription.substring(0, lineStart) + prefix + splashDescription.substring(lineStart);
		const newPos = start + prefix.length;
		requestAnimationFrame(() => {
			textareaEl?.setSelectionRange(newPos, newPos);
			textareaEl?.focus();
		});
	}

	/** Auto-grow a textarea to fit its content */
	function autoGrow(el: HTMLTextAreaElement) {
		el.style.height = 'auto';
		el.style.height = Math.max(40, el.scrollHeight) + 'px';
	}

	/** Svelte action: auto-grow textarea on mount and on input */
	function autogrowAction(el: HTMLTextAreaElement) {
		autoGrow(el);
		const onInput = () => autoGrow(el);
		el.addEventListener('input', onInput);
		return {
			destroy() {
				el.removeEventListener('input', onInput);
			}
		};
	}

	const isSplash = $derived(node.node.display_mode === 'splash');

	// Collapse/expand state
	const cardCollapsed = getCardCollapsedContext();
	let collapsedSet = $state(new Set<string>());
	$effect(() => {
		const unsub = cardCollapsed.subscribe((s) => (collapsedSet = s));
		return unsub;
	});
	const collapsed = $derived(collapsedSet.has(node.node.id));
	const hasChildren = $derived(node.children.length > 0);

	// Whether THIS node is the innermost focused NodeBlock. Drives the
	// focus ring so the user can see which node keyboard shortcuts target.
	let isFocused = $state(false);

	// Progressive disclosure for the 80% case: annotation / typical_evidence /
	// visibility_expression are rare, so they hide behind an "Advanced" toggle.
	// Auto-expand when any of them already has content so existing data is never hidden.
	const hasAdvancedContent = $derived(
		!!(
			node.node.annotation ||
			node.node.typical_evidence ||
			node.node.evidence_required ||
			node.node.visibility_expression ||
			(node.node.translations &&
				Object.values(node.node.translations).some((t) => t.annotation || t.typical_evidence))
		)
	);
	let showAdvanced = $state(hasAdvancedContent);
	// Re-open if content appears (e.g., the user types into a field while it's
	// somehow visible, or content arrives via translations update).
	$effect(() => {
		if (hasAdvancedContent) showAdvanced = true;
	});
</script>

<div
	style="margin-inline-start: {node.depth > 0 && node.depth <= 6 ? 16 : 0}px"
	class="scroll-mt-32 outline-none"
	data-section-id={node.node.id}
	data-builder-node
	tabindex="-1"
	onfocusin={(e) => {
		const target = e.target as HTMLElement;
		const nearestWrapper = target.closest('[data-builder-node]');
		if (nearestWrapper !== e.currentTarget) return;
		isFocused = true;
		setFocusedNode({
			nodeId: node.node.id,
			parent: parentId ?? null,
			siblingIndex: indexWithinParent
		});
	}}
	onfocusout={(e) => {
		const newTarget = e.relatedTarget as HTMLElement | null;
		const newWrapper = newTarget?.closest('[data-builder-node]') ?? null;
		if (newWrapper !== e.currentTarget) {
			isFocused = false;
		}
		if (!newTarget || !newWrapper) {
			setFocusedNode(null);
		}
	}}
>
	<div
		class="bg-surface-50-950 rounded-lg shadow-sm border overflow-hidden transition-shadow
		{isFocused ? 'ring-2 ring-blue-400 ring-offset-1' : ''}
		{isSplash ? 'border-purple-200' : 'border-surface-200-800'}
		{node.depth > 0 ? 'border-l-4 ' + (isSplash ? 'border-l-purple-400' : depthColor) : ''}"
	>
		<!-- Parent breadcrumb for deep nesting -->
		{#if node.depth >= 3 && node.node.parent_urn}
			<div class="px-4 pt-2 pb-0">
				<span class="text-[10px] text-surface-500">
					<i class="fa-solid fa-turn-up fa-rotate-90 mr-1"></i>{m.builderNestedUnder({
						parent: node.node.parent_urn.split(':').pop()?.slice(0, 12) ?? ''
					})}
				</span>
			</div>
		{/if}

		<!-- Status line -->
		<div
			class="px-4 pt-2 text-[11px] {isSplash
				? 'text-purple-400'
				: 'text-surface-500'} flex items-center"
		>
			{#if hasChildren}
				<button
					type="button"
					class="inline-flex items-center justify-center w-4 h-4 text-surface-500 hover:text-surface-600-400 transition-colors mr-1"
					onclick={() => cardCollapsed.toggle(node.node.id)}
					title={collapsed ? m.builderExpandChildren() : m.builderCollapseChildren()}
					aria-label={collapsed ? m.builderExpandChildren() : m.builderCollapseChildren()}
				>
					<i class="fa-solid {collapsed ? 'fa-chevron-right' : 'fa-chevron-down'} text-[10px]"></i>
				</button>
			{/if}
			{#if isSplash}
				<i class="fa-solid fa-display mr-1"></i>
			{/if}
			<span>{statusLine}</span>
		</div>

		<!-- Header -->
		<div
			class="px-4 py-3 {isSplash
				? 'border-b border-purple-100'
				: 'border-b border-surface-100-900'} flex items-start gap-3 group"
		>
			<span class="cursor-grab text-gray-300 group-hover:text-surface-500 mt-1" data-drag-handle>
				<i class="fa-solid fa-grip-vertical text-xs"></i>
			</span>

			{#snippet untranslatedMarker(
				field: string,
				source: string | null | undefined,
				langCode: string
			)}
				{#if source && !getTranslation(node.node.translations, langCode, field)}
					<span class="text-amber-500 ml-1" title={m.builderNotTranslated()}>*</span>
				{/if}
			{/snippet}

			<div class="flex-1 min-w-0 space-y-1">
				{#if $activeLanguageStore}
					{@const lang = $activeLanguageStore}
					<!-- Translation mode: show source readonly + editable translation side by side -->
					<div class="flex items-center gap-2">
						<input
							type="text"
							value={node.node.ref_id ?? ''}
							placeholder={m.frameworkRefId()}
							class="w-24 text-xs font-mono bg-transparent border-0 border-b border-transparent hover:border-surface-300-700 focus:border-blue-500 px-0.5 py-0.5 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 transition-colors text-surface-600-400"
							onblur={(e) => saveField('ref_id', e.currentTarget.value || null)}
						/>
					</div>
					<div>
						<label
							class="text-[10px] font-semibold uppercase tracking-wider text-surface-500 block"
						>
							{m.name()}{@render untranslatedMarker('name', node.node.name, lang)}
						</label>
						<div class="grid grid-cols-2 gap-3">
							<input
								type="text"
								value={node.node.name ?? ''}
								readonly
								class="text-sm font-medium bg-transparent border-0 border-b border-transparent py-0.5 text-surface-500 cursor-default"
							/>
							<input
								type="text"
								value={getTranslation(node.node.translations, lang, 'name')}
								placeholder={isSplash ? m.builderTranslateTitle() : m.builderTranslateName()}
								class="text-sm font-medium bg-transparent border-0 border-b border-transparent hover:border-blue-300 focus:border-blue-500 px-0.5 py-0.5 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 transition-colors"
								onblur={(e) =>
									saveField(
										'translations',
										withTranslation(node.node.translations, lang, 'name', e.currentTarget.value)
									)}
							/>
						</div>
					</div>
					{#if node.node.urn}
						<button
							type="button"
							class="inline-flex items-center gap-1 text-[10px] font-mono text-gray-300 hover:text-surface-600-400 transition-colors truncate max-w-full text-left group/urn"
							onclick={() => urnCopy.copy(node.node.urn ?? '')}
						>
							<i
								class="fa-solid {urnCopy.copied ? 'fa-check text-green-500' : 'fa-copy'} text-[9px]"
							></i>
							{#if urnCopy.copied}
								<span class="text-green-500">{m.copied()}</span>
							{:else}
								{node.node.urn}
							{/if}
						</button>
					{/if}

					{#if !isSplash}
						<!-- Description side-by-side -->
						<div>
							<label
								class="text-[10px] font-semibold uppercase tracking-wider text-surface-500 block"
							>
								{m.description()}{@render untranslatedMarker(
									'description',
									node.node.description,
									lang
								)}
							</label>
							<div class="grid grid-cols-2 gap-3">
								<textarea
									value={node.node.description ?? ''}
									readonly
									rows="3"
									use:autogrowAction
									class="w-full text-xs text-gray-300 bg-transparent border-0 border-b border-transparent resize-none py-0.5 cursor-default"
								></textarea>
								<textarea
									value={getTranslation(node.node.translations, lang, 'description')}
									placeholder={m.builderTranslateDescription()}
									rows="3"
									use:autogrowAction
									class="w-full text-xs bg-transparent border-0 border-b border-transparent hover:border-blue-300 focus:border-blue-500 px-0.5 py-0.5 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 transition-colors resize-none"
									onblur={(e) =>
										saveField(
											'translations',
											withTranslation(
												node.node.translations,
												lang,
												'description',
												e.currentTarget.value
											)
										)}
								></textarea>
							</div>
						</div>

						<!-- Advanced fields toggle (mirrors non-translation mode) -->
						<button
							type="button"
							class="text-[10px] font-medium uppercase tracking-wider text-surface-500 hover:text-surface-600-400 transition-colors inline-flex items-center gap-1 mt-2"
							onclick={() => (showAdvanced = !showAdvanced)}
							aria-expanded={showAdvanced}
						>
							<i class="fa-solid {showAdvanced ? 'fa-chevron-down' : 'fa-chevron-right'} text-[8px]"
							></i>
							{m.builderAdvanced()}
							{#if !showAdvanced}
								<span class="text-gray-300 normal-case tracking-normal font-normal">
									— {node.node.assessable
										? m.builderAdvancedAnnotationEvidence()
										: m.builderAdvancedAnnotation()}
								</span>
							{/if}
						</button>

						{#if showAdvanced}
							<!-- Annotation side-by-side -->
							<div>
								<label
									class="text-[10px] font-semibold uppercase tracking-wider text-surface-500 block"
								>
									{m.annotation()}{@render untranslatedMarker(
										'annotation',
										node.node.annotation,
										lang
									)}
								</label>
								<div class="grid grid-cols-2 gap-3">
									<textarea
										value={node.node.annotation ?? ''}
										readonly
										rows="2"
										use:autogrowAction
										class="w-full text-xs text-gray-300 bg-transparent border-0 border-b border-transparent resize-none py-0.5 cursor-default"
									></textarea>
									<textarea
										value={getTranslation(node.node.translations, lang, 'annotation')}
										placeholder={m.builderTranslateAnnotation()}
										rows="2"
										use:autogrowAction
										class="w-full text-xs bg-transparent border-0 border-b border-transparent hover:border-blue-300 focus:border-blue-500 px-0.5 py-0.5 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 transition-colors resize-none"
										onblur={(e) =>
											saveField(
												'translations',
												withTranslation(
													node.node.translations,
													lang,
													'annotation',
													e.currentTarget.value
												)
											)}
									></textarea>
								</div>
							</div>
						{/if}
						{#if showAdvanced && node.node.assessable && !isQuickForm}
							<!-- Typical evidence side-by-side -->
							<div>
								<label
									class="text-[10px] font-semibold uppercase tracking-wider text-surface-500 block"
								>
									{m.typicalEvidence()}{@render untranslatedMarker(
										'typical_evidence',
										node.node.typical_evidence,
										lang
									)}
								</label>
								<div class="grid grid-cols-2 gap-3">
									<textarea
										value={node.node.typical_evidence ?? ''}
										readonly
										rows="2"
										use:autogrowAction
										class="w-full text-xs text-gray-300 bg-transparent border-0 border-b border-transparent resize-none py-0.5 cursor-default"
									></textarea>
									<textarea
										value={getTranslation(node.node.translations, lang, 'typical_evidence')}
										placeholder={m.builderTranslateTypicalEvidence()}
										rows="2"
										use:autogrowAction
										class="w-full text-xs bg-transparent border-0 border-b border-transparent hover:border-blue-300 focus:border-blue-500 px-0.5 py-0.5 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 transition-colors resize-none"
										onblur={(e) =>
											saveField(
												'translations',
												withTranslation(
													node.node.translations,
													lang,
													'typical_evidence',
													e.currentTarget.value
												)
											)}
									></textarea>
								</div>
							</div>
						{/if}
					{/if}
				{:else}
					<!-- Normal (non-translation) mode -->
					<div class="flex items-center gap-2">
						<input
							type="text"
							value={node.node.ref_id ?? ''}
							placeholder={m.frameworkRefId()}
							class="w-24 text-xs font-mono bg-transparent border-0 border-b border-transparent hover:border-surface-300-700 focus:{isSplash
								? 'border-purple-500'
								: 'border-blue-500'} px-0.5 py-0.5 outline-none focus-visible:ring-2 {isSplash
								? 'focus-visible:ring-purple-500/40'
								: 'focus-visible:ring-blue-500/40'} transition-colors text-surface-600-400"
							onblur={(e) => saveField('ref_id', e.currentTarget.value || null)}
						/>
						<div class="relative flex-1">
							<input
								type="text"
								value={node.node.name ?? ''}
								placeholder={isSplash
									? m.builderSplashScreenTitlePlaceholder()
									: node.node.description
										? node.node.description.slice(0, 60) +
											(node.node.description.length > 60 ? '...' : '')
										: isQuickForm
											? m.builderPageNamePlaceholder()
											: m.builderNodeNamePlaceholder()}
								class="w-full text-sm font-medium bg-transparent border-0 border-b border-transparent hover:border-surface-300-700 focus:{isSplash
									? 'border-purple-500'
									: 'border-blue-500'} px-0.5 py-0.5 outline-none focus-visible:ring-2 {isSplash
									? 'focus-visible:ring-purple-500/40'
									: 'focus-visible:ring-blue-500/40'} transition-colors"
								onblur={(e) => saveField('name', e.currentTarget.value || null)}
							/>
							{#if nameLength > 0}
								<span
									class="absolute right-0 top-0 text-[10px] {nameLength > 180
										? 'text-red-500 font-medium'
										: 'text-gray-300'}"
								>
									{nameLength}/200
								</span>
							{/if}
						</div>
					</div>
					{#if node.node.urn}
						<button
							type="button"
							class="inline-flex items-center gap-1 text-[10px] font-mono text-gray-300 hover:text-surface-600-400 transition-colors truncate max-w-full text-left group/urn"
							onclick={() => urnCopy.copy(node.node.urn ?? '')}
						>
							<i
								class="fa-solid {urnCopy.copied ? 'fa-check text-green-500' : 'fa-copy'} text-[9px]"
							></i>
							{#if urnCopy.copied}
								<span class="text-green-500">{m.copied()}</span>
							{:else}
								{node.node.urn}
							{/if}
						</button>
					{/if}
				{/if}
			</div>

			<!-- Right controls: Assessable checkbox, Display mode select, Delete -->
			<div class="flex items-center gap-2 shrink-0">
				{#if !isQuickForm}
					{#if !isSplash}
						<label
							class="flex items-center gap-1.5 text-xs text-surface-500 cursor-pointer hover:text-surface-600-400 transition-colors"
							title={m.builderAssessableTooltip()}
						>
							<input
								type="checkbox"
								checked={node.node.assessable}
								onchange={(e) => saveField('assessable', e.currentTarget.checked)}
								class="w-4 h-4 rounded border-surface-300-700 cursor-pointer"
							/>
							{m.builderAssessable()}
						</label>
					{/if}
					<select
						value={node.node.display_mode}
						onchange={(e) =>
							builder.setDisplayMode(node.node.id, e.currentTarget.value as 'default' | 'splash')}
						class="text-xs bg-transparent border-b border-surface-200-800 focus:border-blue-500 outline-none"
						title={m.builderDisplayMode()}
					>
						<option value="default">{m.builderDefaultMode()}</option>
						<option value="splash">{m.builderSplashMode()}</option>
					</select>
				{/if}
				<ConfirmAction
					onconfirm={() => builder.deleteNode(node.node.id)}
					confirmLabel={m.delete()}
					triggerClass="opacity-0 group-hover:opacity-100 text-gray-300 hover:text-red-500 transition-all"
					confirmClass="text-xs text-red-600 font-medium px-2 py-0.5 rounded bg-red-50"
				/>
			</div>
		</div>

		<!-- Body: branches on display_mode -->
		{#if isSplash}
			<!-- Markdown editor body (ported from SplashScreenBlock) -->
			<div class="px-4 py-3">
				{#if $activeLanguageStore}
					<!-- Side-by-side translation mode -->
					<div class="grid grid-cols-2 gap-4">
						<!-- Source (read-only preview) -->
						<div>
							<span class="text-[10px] text-surface-500 uppercase tracking-wider mb-1 block"
								>{m.builderSplashSource()}</span
							>
							<div
								class="min-h-[120px] bg-surface-50-950 border border-surface-100-900 rounded-lg px-3 py-2"
							>
								{#if splashDescription.trim()}
									<MarkdownRenderer content={splashDescription} />
								{:else}
									<p class="text-sm text-gray-300 italic">{m.builderSplashNoSourceContent()}</p>
								{/if}
							</div>
						</div>
						<!-- Target (editable) -->
						<div>
							<span
								class="text-[10px] text-blue-600 uppercase tracking-wider font-medium mb-1 block"
							>
								{$activeLanguageStore.toUpperCase()}
							</span>
							<textarea
								bind:value={splashTransDescription}
								onblur={saveTransDescription}
								placeholder={m.builderTranslateMarkdown()}
								rows="6"
								class="w-full text-sm bg-surface-50-950 border border-surface-200-800 rounded-lg px-3 py-2 outline-none focus:border-purple-400 focus:ring-2 focus:ring-purple-500/20 transition-colors resize-y font-mono"
							></textarea>
						</div>
					</div>
				{:else}
					<!-- Normal editing mode: toolbar + textarea or preview -->
					<div class="flex items-center gap-1 mb-2">
						<div class="flex rounded-lg border border-surface-200-800 overflow-hidden">
							<button
								class="px-2.5 py-1 text-xs font-medium transition-colors {splashMode === 'edit'
									? 'bg-purple-500 text-white'
									: 'bg-surface-50-950 text-surface-600-400 hover:bg-surface-100-900'}"
								onclick={() => (splashMode = 'edit')}
							>
								<i class="fa-solid fa-pen mr-1 text-[10px]"></i>{m.edit()}
							</button>
							<button
								class="px-2.5 py-1 text-xs font-medium border-l border-surface-200-800 transition-colors {splashMode ===
								'preview'
									? 'bg-purple-500 text-white'
									: 'bg-surface-50-950 text-surface-600-400 hover:bg-surface-100-900'}"
								onclick={() => (splashMode = 'preview')}
							>
								<i class="fa-solid fa-eye mr-1 text-[10px]"></i>{m.builderPreview()}
							</button>
						</div>

						{#if splashMode === 'edit'}
							<div class="flex items-center gap-0.5 ml-2 border-l border-surface-200-800 pl-2">
								<button
									class="p-1.5 rounded text-surface-500 hover:text-surface-600-400 hover:bg-surface-100-900 transition-colors"
									onclick={() => wrapSelection('**', '**')}
									title={m.builderSplashBold()}
								>
									<i class="fa-solid fa-bold text-xs"></i>
								</button>
								<button
									class="p-1.5 rounded text-surface-500 hover:text-surface-600-400 hover:bg-surface-100-900 transition-colors"
									onclick={() => wrapSelection('*', '*')}
									title={m.builderSplashItalic()}
								>
									<i class="fa-solid fa-italic text-xs"></i>
								</button>
								<button
									class="p-1.5 rounded text-surface-500 hover:text-surface-600-400 hover:bg-surface-100-900 transition-colors"
									onclick={() => insertLinePrefix('# ')}
									title={m.builderSplashHeading()}
								>
									<i class="fa-solid fa-heading text-xs"></i>
								</button>
								<button
									class="p-1.5 rounded text-surface-500 hover:text-surface-600-400 hover:bg-surface-100-900 transition-colors"
									onclick={() => insertLinePrefix('- ')}
									title={m.builderSplashBulletList()}
								>
									<i class="fa-solid fa-list-ul text-xs"></i>
								</button>
								<button
									class="p-1.5 rounded text-surface-500 hover:text-surface-600-400 hover:bg-surface-100-900 transition-colors"
									onclick={() => insertLinePrefix('1. ')}
									title={m.builderSplashNumberedList()}
								>
									<i class="fa-solid fa-list-ol text-xs"></i>
								</button>
								<button
									class="p-1.5 rounded text-surface-500 hover:text-surface-600-400 hover:bg-surface-100-900 transition-colors"
									onclick={() => wrapSelection('[', '](url)')}
									title={m.builderSplashLink()}
								>
									<i class="fa-solid fa-link text-xs"></i>
								</button>
								<button
									class="p-1.5 rounded text-surface-500 hover:text-surface-600-400 hover:bg-surface-100-900 transition-colors"
									onclick={() =>
										insertAtCursor(
											'\n| Column 1 | Column 2 |\n|----------|----------|\n| Cell     | Cell     |\n'
										)}
									title={m.builderSplashTable()}
								>
									<i class="fa-solid fa-table text-xs"></i>
								</button>
							</div>
						{/if}
					</div>

					<!-- Content area -->
					{#if splashMode === 'edit'}
						<textarea
							bind:value={splashDescription}
							bind:this={textareaEl}
							onblur={saveDescription}
							placeholder={m.builderSplashEditPlaceholder()}
							rows="6"
							class="w-full text-sm bg-surface-50-950 border border-surface-200-800 rounded-lg px-3 py-2 outline-none focus:border-purple-400 focus:ring-2 focus:ring-purple-500/20 transition-colors resize-y font-mono"
						></textarea>
					{:else}
						<div
							class="min-h-[120px] bg-surface-50-950 border border-surface-200-800 rounded-lg px-4 py-3"
						>
							{#if splashDescription.trim()}
								<MarkdownRenderer content={splashDescription} />
							{:else}
								<p class="text-sm text-surface-500 italic">
									{m.builderSplashNoContent()}
								</p>
							{/if}
						</div>
					{/if}
				{/if}
			</div>
		{:else}
			<!-- Default (non-splash) body: description (always) + advanced section -->
			{#if !$activeLanguageStore}
				<div class="px-4 pt-2 pb-0 space-y-2">
					<div>
						<label
							class="text-[10px] font-semibold uppercase tracking-wider text-surface-500 block"
						>
							{m.description()}
						</label>
						<textarea
							value={node.node.description ?? ''}
							placeholder={m.builderDescriptionOptional()}
							rows="3"
							use:autogrowAction
							class="w-full text-xs text-surface-600-400 bg-transparent border-0 border-b border-transparent hover:border-surface-300-700 focus:border-blue-500 px-0.5 py-0.5 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 transition-colors resize-none"
							onblur={(e) => saveField('description', e.currentTarget.value || null)}
						></textarea>
					</div>

					<!-- Advanced fields toggle -->
					<button
						type="button"
						class="text-[10px] font-medium uppercase tracking-wider text-surface-500 hover:text-surface-600-400 transition-colors inline-flex items-center gap-1"
						onclick={() => (showAdvanced = !showAdvanced)}
						aria-expanded={showAdvanced}
					>
						<i class="fa-solid {showAdvanced ? 'fa-chevron-down' : 'fa-chevron-right'} text-[8px]"
						></i>
						{m.builderAdvanced()}
						{#if !showAdvanced}
							<span class="text-gray-300 normal-case tracking-normal font-normal">
								— {node.node.assessable
									? m.builderAdvancedAnnotationEvidenceVisibility()
									: m.builderAdvancedAnnotationVisibility()}
							</span>
						{/if}
					</button>

					{#if showAdvanced}
						<div class="space-y-2 pt-1">
							{#if !isQuickForm}
								<div class="w-32">
									<label
										class="text-[10px] font-semibold uppercase tracking-wider text-surface-500 block"
									>
										{m.builderWeight()}
									</label>
									<input
										type="number"
										value={node.node.weight}
										min="1"
										class="w-full text-xs text-surface-600-400 bg-transparent border-0 border-b border-transparent hover:border-surface-300-700 focus:border-blue-500 px-0.5 py-0.5 outline-hidden focus-visible:ring-2 focus-visible:ring-blue-500/40 transition-colors"
										onchange={(e) => {
											const val = Number(e.currentTarget.value) || 1;
											saveField('weight', val);
										}}
									/>
								</div>
							{/if}
							<div>
								<label
									class="text-[10px] font-semibold uppercase tracking-wider text-surface-500 block"
								>
									{m.annotation()}
								</label>
								<textarea
									value={node.node.annotation ?? ''}
									placeholder={m.builderAnnotationPlaceholder()}
									rows="2"
									use:autogrowAction
									class="w-full text-xs text-surface-600-400 bg-transparent border-0 border-b border-transparent hover:border-surface-300-700 focus:border-blue-500 px-0.5 py-0.5 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 transition-colors resize-none"
									onblur={(e) => saveField('annotation', e.currentTarget.value || null)}
								></textarea>
							</div>
							{#if node.node.assessable && !isQuickForm}
								<div>
									<label
										class="text-[10px] font-semibold uppercase tracking-wider text-surface-500 block"
									>
										{m.typicalEvidence()}
									</label>
									<textarea
										value={node.node.typical_evidence ?? ''}
										placeholder={m.builderTypicalEvidencePlaceholder()}
										rows="2"
										use:autogrowAction
										class="w-full text-xs text-surface-600-400 bg-transparent border-0 border-b border-transparent hover:border-surface-300-700 focus:border-blue-500 px-0.5 py-0.5 outline-none focus-visible:ring-2 focus-visible:ring-blue-500/40 transition-colors resize-none"
										onblur={(e) => saveField('typical_evidence', e.currentTarget.value || null)}
									></textarea>
								</div>
								<label
									class="flex items-center gap-1.5 text-xs text-surface-500 cursor-pointer hover:text-surface-600-400 transition-colors"
									title={m.builderEvidenceRequiredHint()}
								>
									<input
										type="checkbox"
										checked={node.node.evidence_required}
										onchange={(e) => saveField('evidence_required', e.currentTarget.checked)}
										class="w-4 h-4 rounded border-surface-300-700 cursor-pointer"
									/>
									{m.builderEvidenceRequiredLabel()}
								</label>
							{/if}
						</div>
					{/if}
				</div>
			{/if}

			<!-- Implementation groups — editable on any node, not just assessable ones.
			     Ancestors can carry IGs (e.g. ISO 27001's annex-a has ['SoA']) and
			     the audit-tree filter honours them. -->
			{#if !isQuickForm && $frameworkStore.implementation_groups_definition && $frameworkStore.implementation_groups_definition.length > 0}
				<div class="px-4 py-2 border-b border-surface-100-900">
					<span class="text-xs text-surface-600-400 mr-2"
						>{m.builderImplementationGroupsLabel()}</span
					>
					{#each $frameworkStore.implementation_groups_definition as ig}
						{@const refId = (ig as Record<string, string>).ref_id}
						{@const igLabel = (ig as Record<string, string>).name || refId}
						{@const selected = (node.node.implementation_groups ?? []).includes(refId)}
						<button
							type="button"
							class="text-xs px-2 py-0.5 rounded-full border mr-1 transition-colors {selected
								? 'bg-blue-100 border-blue-300 text-blue-700'
								: 'bg-surface-50-950 border-surface-200-800 text-surface-500 hover:border-surface-300-700'}"
							title={(ig as Record<string, string>).description || igLabel}
							onclick={() => {
								const current = node.node.implementation_groups ?? [];
								const next = selected ? current.filter((g) => g !== refId) : [...current, refId];
								builder.updateNode(node.node.id, { implementation_groups: next });
							}}
						>
							{igLabel}
						</button>
					{/each}
				</div>
			{/if}

			<!-- Reference controls & threats: language-neutral URN links, editable
			     like the implementation-group pills above (also in translation mode). -->
			{#if !isQuickForm}
				<ReferentialLinks {node} kind="reference_controls" />
				<ReferentialLinks {node} kind="threats" />
			{/if}
		{/if}

		<!-- CEL visibility expression: inside Advanced for default nodes, always-on for splash -->
		{#if isSplash || showAdvanced}
			<div class="px-4 py-2 {isSplash ? 'border-t border-purple-100' : ''}">
				<label
					class="text-[10px] font-semibold uppercase tracking-wider text-surface-500 block mb-1"
				>
					{m.builderVisibilityExpression()}
					<span
						class="text-surface-500 ml-1 normal-case"
						title={m.builderVisibilityExpressionTooltip()}>&#9432;</span
					>
				</label>
				<CelInput
					class="w-full text-xs px-2 py-1 border border-surface-200-800 rounded font-mono bg-surface-50-950 focus:bg-surface-50-950 focus:{isSplash
						? 'border-purple-300'
						: 'border-blue-300'} focus:outline-none"
					placeholder={m.builderVisibilityExpressionPlaceholder()}
					value={node.node.visibility_expression ?? ''}
					catalog={celCatalog()}
					place={{ where: 'visibility' }}
					oncommit={(value) => saveField('visibility_expression', value || null)}
				/>
			</div>
		{/if}

		{#if isQuickForm}
			<div class="px-4 py-2 flex items-center gap-2">
				<label
					class="text-[10px] font-semibold uppercase tracking-wider text-surface-500"
					for="page-aggregation-{node.node.id}"
				>
					{m.builderPageScore()}
					<span class="text-surface-500 ml-1 normal-case" title={m.builderPageScoreTooltip()}
						>&#9432;</span
					>
				</label>
				<select
					id="page-aggregation-{node.node.id}"
					class="text-xs border border-surface-200-800 rounded px-2 py-0.5 bg-surface-50-950"
					value={node.node.aggregation ?? 'sum'}
					onchange={(e) =>
						saveField(
							'aggregation',
							e.currentTarget.value === 'sum' ? null : e.currentTarget.value
						)}
					data-testid="page-aggregation"
				>
					<option value="sum">{m.sum()}</option>
					<option value="max">{m.maximum()}</option>
					<option value="mean">{m.average()}</option>
				</select>
			</div>
		{/if}

		<!-- Questions (only for assessable non-splash nodes) -->
		{#if node.node.assessable && !isSplash}
			<div class="px-4 py-3 space-y-1">
				{#each node.questions as bq, qIndex (bq.question.id)}
					<div
						class:opacity-50={questionDrag.draggedIndex === qIndex}
						draggable="false"
						onmousedown={questionDrag.recordMousedown}
						ondragstart={(e) => questionDrag.handleDragStart(e, qIndex)}
						ondragover={questionDrag.handleDragOver}
						ondrop={(e) => questionDrag.handleDrop(e, qIndex)}
						ondragend={questionDrag.handleDragEnd}
						role="listitem"
					>
						<QuestionEditor
							question={bq.question}
							reqNodeId={node.node.id}
							{qIndex}
							siblingQuestions={allQuestions}
						/>
					</div>
				{/each}

				<button
					type="button"
					class="w-full py-2 border-2 border-dashed border-surface-200-800 rounded-lg text-xs text-surface-500 hover:text-surface-600-400 hover:border-surface-300-700 transition-colors"
					onclick={() => builder.addQuestion(node.node.id)}
				>
					<i class="fa-solid fa-plus mr-1"></i>{m.builderAddQuestion()}
				</button>
			</div>
		{/if}

		<!-- Error display (shared) -->
		{#if $errorsStore.has(`node-${node.node.id}`)}
			<div class="px-4 py-2 bg-red-50 border-t border-red-200">
				<p class="text-xs text-red-600">{$errorsStore.get(`node-${node.node.id}`)}</p>
			</div>
		{/if}
	</div>

	<!-- Add child button (outside card to avoid overflow-hidden clipping the dropdown) -->
	{#if node.node.urn && !isQuickForm}
		<AddNodeMenu
			parent={node.node.id}
			triggerLabel={m.builderAddChild()}
			triggerClass="w-full py-1 text-[11px] text-gray-300 hover:text-surface-600-400 transition-colors"
			onBeforeAdd={() => cardCollapsed.expand(node.node.id)}
		/>
	{/if}

	<!-- Add sibling below button -->
	{#if parentId !== undefined}
		{#if isQuickForm}
			<button
				type="button"
				class="w-full py-1 text-[11px] text-gray-300 hover:text-surface-600-400 transition-colors"
				onclick={() =>
					builder.addNode({
						parent: parentId,
						afterIndex: indexWithinParent,
						preset: 'requirement'
					})}
			>
				<i class="fa-solid fa-plus mr-1"></i>{m.builderAddPageBelow()}
			</button>
		{:else}
			<AddNodeMenu
				parent={parentId}
				afterIndex={indexWithinParent}
				triggerLabel={m.builderAddSiblingBelow()}
				triggerClass="w-full py-1 text-[11px] text-gray-300 hover:text-surface-600-400 transition-colors"
			/>
		{/if}
	{/if}

	<!-- Recursive children -->
	{#if node.children.length > 0 && !collapsed}
		<div class="space-y-3 mt-2">
			{#each node.children as child, childIndex (child.node.id)}
				<div
					class:opacity-50={childDrag.draggedIndex === childIndex}
					draggable="false"
					onmousedown={childDrag.recordMousedown}
					ondragstart={(e) => childDrag.handleDragStart(e, childIndex)}
					ondragover={childDrag.handleDragOver}
					ondrop={(e) => childDrag.handleDrop(e, childIndex)}
					ondragend={childDrag.handleDragEnd}
					role="listitem"
				>
					<svelte:self node={child} parentId={node.node.id} indexWithinParent={childIndex} />
				</div>
			{/each}
		</div>
	{/if}
	{#if node.children.length > 0 && collapsed}
		<div class="ml-4 mt-1 text-[10px] text-surface-500 italic">
			{m.builderChildrenHidden({ count: node.children.length })}
		</div>
	{/if}
</div>
