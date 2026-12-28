<script lang="ts">
	import { GHOST, GHOST_DELETE } from './styles.js';
	import { m } from '#paraglide/messages.js';
	import TileEditor from './TileEditor.svelte';

	type Item = {
		id?: string;
		icon: string;
		title: string;
		description: string;
		kind: string;
		target: Record<string, any>;
	};
	type Section = { title: string; description: string; layout: string; items: Item[] };

	let {
		section,
		sections,
		si,
		ctx,
		folded,
		openItems,
		onToggle,
		onToggleItem,
		onMoveSection,
		onRemoveSection,
		onAddItem,
		onMoveItem,
		onRemoveItem,
		onMoveToGroup,
		onUpload
	}: {
		section: Section;
		sections: Section[];
		si: number;
		ctx: any;
		folded: boolean;
		openItems: Set<unknown>;
		onToggle: () => void;
		onToggleItem: (item: Item) => void;
		onMoveSection: (dir: -1 | 1) => void;
		onRemoveSection: () => void;
		onAddItem: () => void;
		onMoveItem: (ii: number, dir: -1 | 1) => void;
		onRemoveItem: (ii: number) => void;
		onMoveToGroup: (ii: number, targetSi: number) => void;
		onUpload: (item: Item, e: Event) => void;
	} = $props();
</script>

<section
	id="group-{si}"
	class="scroll-mt-32 scroll-mb-24 rounded-xl border border-surface-300-700 bg-white shadow-md dark:bg-surface-950"
>
	<header
		class="flex items-center gap-3 bg-primary-500/10 px-4 py-3 dark:bg-primary-500/20 {folded
			? 'rounded-xl'
			: 'rounded-t-xl border-b border-surface-300-700'}"
	>
		<button
			type="button"
			onclick={onToggle}
			aria-expanded={!folded}
			aria-label="{folded ? m.expand() : m.collapse()} {section.title}"
			class="grid h-8 w-8 shrink-0 cursor-pointer place-items-center rounded-lg text-primary-700-300 hover:bg-primary-500/10"
		>
			<i class="fa-solid fa-chevron-right text-sm transition-transform {folded ? '' : 'rotate-90'}"
			></i>
		</button>
		<input
			bind:value={section.title}
			placeholder={m.groupTitle()}
			aria-label={m.groupTitle()}
			class="min-w-0 grow rounded-md border border-transparent bg-transparent px-2 py-1 text-base font-bold hover:border-primary-500/40 focus:border-primary-500 focus:bg-surface-50-950 focus:outline-none"
		/>
		<span
			class="rounded-full bg-primary-500/15 px-2 py-0.5 text-xs font-semibold tabular-nums text-primary-700-300"
			>{section.items.length}</span
		>
		{#if ctx.isPublic}
			<select
				bind:value={section.layout}
				aria-label={m.portalSectionLayout()}
				title={m.portalSectionLayout()}
				class="select w-auto rounded-full border-surface-300-700 bg-white dark:bg-surface-950 py-1 pl-3 pr-8 text-xs font-medium"
			>
				<option value="">{m.portalLayoutAutomatic()}</option>
				<option value="grid">{m.portalLayoutCards()}</option>
				<option value="list">{m.portalLayoutList()}</option>
			</select>
		{/if}
		<div class="flex gap-1">
			<button onclick={() => onMoveSection(-1)} class={GHOST} aria-label={m.moveGroupUp()}
				><i class="fa-solid fa-chevron-up"></i></button
			>
			<button onclick={() => onMoveSection(1)} class={GHOST} aria-label={m.moveGroupDown()}
				><i class="fa-solid fa-chevron-down"></i></button
			>
			<button
				onclick={onRemoveSection}
				class={GHOST_DELETE}
				aria-label={m.delete()}
				title={m.delete()}><i class="fa-solid fa-trash"></i></button
			>
		</div>
	</header>

	<!-- One surface per group: items are rows, so the only gray left is the page around. -->
	<div class="divide-y divide-surface-200-800" hidden={folded}>
		<input
			bind:value={section.description}
			placeholder={m.groupDescription()}
			aria-label={m.groupDescription()}
			class="block w-full border-x-0 border-t-0 bg-transparent px-6 py-2.5 text-sm text-surface-700-300 placeholder:text-surface-600-400 hover:bg-surface-50-950 focus:bg-surface-50-950 focus:outline-2 focus:-outline-offset-2 focus:outline-primary-500"
		/>
		<!-- Keyed on the object: ids are optional, and unkeyed the per-tile form state
		     would land on a neighbour when reordering. -->
		{#each section.items as item, ii (item)}
			<TileEditor
				{item}
				{ctx}
				{sections}
				{si}
				{ii}
				open={openItems.has(item)}
				onToggle={() => onToggleItem(item)}
				onMoveItem={(dir) => onMoveItem(ii, dir)}
				onRemoveItem={() => onRemoveItem(ii)}
				onMoveToGroup={(targetSi) => onMoveToGroup(ii, targetSi)}
				{onUpload}
			/>
		{/each}
		<button
			onclick={onAddItem}
			class="flex w-full items-center gap-2 rounded-b-xl px-6 py-3 text-sm font-semibold text-primary-700-300 transition-colors hover:bg-primary-500/10"
		>
			<i class="fa-solid fa-plus"></i>{m.addItem()}
		</button>
	</div>
</section>
