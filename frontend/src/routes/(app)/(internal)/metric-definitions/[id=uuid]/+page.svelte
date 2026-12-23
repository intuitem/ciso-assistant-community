<script lang="ts">
	import type { PageData, ActionData } from './$types';
	import DetailView from '#lib/components/DetailView/DetailView.svelte';
	import MergeDefinitionModal from '#lib/components/Modals/MergeDefinitionModal.svelte';
	import CollectionMatrix from '#lib/components/Metrology/CollectionMatrix.svelte';
	import { getModalStore } from '#lib/components/Modals/stores.js';
	import { m } from '#paraglide/messages.js';
	import { page } from '$app/state';

	interface Props {
		data: PageData;
		form: ActionData;
	}
	let { data, form }: Props = $props();
	const definition = $derived(data.data);
	const modalStore = getModalStore();

	// A definition from a library or with a formula stays as it is: only
	// one somebody defined by hand can be merged away.
	const mergeable = $derived(!!definition?.id && !definition?.library && !definition?.is_derived);
	function openMerge() {
		modalStore.trigger({
			type: 'component',
			component: { ref: MergeDefinitionModal, props: { definition } }
		});
	}

	// Overview holds the definition and its metrics; Tracking, who recorded
	// what. The tab lives in the address so a list can link straight to it.
	const collection = $derived(data.collection);
	const tab = $derived(
		page.url.searchParams.get('tab') === 'tracking' && collection ? 'tracking' : 'overview'
	);
	function hrefFor(change: { tab?: string; periods?: number; frequency?: string }): string {
		const params = new URLSearchParams(page.url.search);
		params.set('tab', change.tab ?? 'tracking');
		if (change.periods) params.set('periods', String(change.periods));
		if (change.frequency) params.set('frequency', change.frequency);
		return `${page.url.pathname}?${params}`;
	}
	// Each metric at its own frequency, as the lists count them: both tabs
	// have it, the matrix is read for Tracking only.
	const lateNow = $derived(definition?.collection?.late ?? 0);
</script>

{#if definition?.collection}
	<div class="flex items-center gap-6 border-b border-surface-200-800 mb-4" role="tablist">
		<a
			href={hrefFor({ tab: 'overview' })}
			role="tab"
			aria-selected={tab === 'overview'}
			data-sveltekit-reset="false"
			class="h-10 inline-flex items-center border-b-2 text-sm font-semibold {tab === 'overview'
				? 'border-primary-500 text-surface-950-50'
				: 'border-transparent text-surface-500 hover:text-surface-800'}"
			data-testid="definition-tab-overview">{m.overview()}</a
		>
		<a
			href={hrefFor({ tab: 'tracking' })}
			role="tab"
			aria-selected={tab === 'tracking'}
			data-sveltekit-reset="false"
			class="h-10 inline-flex items-center gap-2 border-b-2 text-sm font-semibold {tab ===
			'tracking'
				? 'border-primary-500 text-surface-950-50'
				: 'border-transparent text-surface-500 hover:text-surface-800'}"
			data-testid="definition-tab-tracking"
			>{m.tracking()}
			{#if lateNow > 0}
				<span
					class="text-xs font-semibold px-2 py-px rounded-full bg-amber-100 dark:bg-amber-900/60 text-amber-800 dark:text-amber-200"
					>{m.collectionLatePill({ count: lateNow })}</span
				>
			{/if}
		</a>
	</div>
{/if}

{#if tab === 'tracking' && collection}
	<CollectionMatrix {definition} {collection} periodCount={data.collectionPeriods} {hrefFor} />
{/if}

<div class={tab === 'overview' ? '' : 'hidden'}>
	<DetailView {data} {form} exclude={['collection']}>
		{#snippet actions()}
			{#if mergeable}
				<button
					type="button"
					class="btn preset-tonal-primary h-fit"
					onclick={openMerge}
					data-testid="merge-definition-button"
				>
					<i class="fa-solid fa-code-merge mr-2" aria-hidden="true"></i>{m.mergeDefinitionAction()}
				</button>
			{/if}
		{/snippet}
	</DetailView>
</div>
