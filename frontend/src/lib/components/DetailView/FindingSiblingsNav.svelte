<script lang="ts">
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { m } from '#paraglide/messages.js';
	import { getModalStore } from '#lib/components/Modals/stores.js';

	interface Props {
		findingId: string;
	}

	let { findingId }: Props = $props();

	const modalStore = getModalStore();

	type Siblings = { previous: string | null; next: string | null };
	let siblings = $state<Siblings>({ previous: null, next: null });

	// The list's ordering/filters carried in the URL (e.g. ?ordering=severity),
	// reused for the lookup and propagated to the neighbour.
	const context = $derived(page.url.search);

	$effect(() => {
		// Prefetch on mount, refetch when the finding or its context changes.
		const id = findingId;
		const query = context;
		// Drop stale neighbours so a click during the refetch can't use them.
		siblings = { previous: null, next: null };
		let active = true;
		fetch(`/findings/${id}/siblings/${query}`)
			.then((res) => (res.ok ? res.json() : { previous: null, next: null }))
			.then((data: Siblings) => {
				if (active) siblings = data;
			})
			.catch(() => {
				if (active) siblings = { previous: null, next: null };
			});
		return () => {
			active = false;
		};
	});

	function go(id: string | null): void {
		if (!id) return;
		const url = `/findings/${id}${context}`;
		// eslint-disable-next-line svelte/no-navigation-without-resolve -- internal path built from a sibling id returned by the API
		goto(url);
	}

	function onKeydown(event: KeyboardEvent): void {
		// Not ours: a consumed event, an open modal, or a modified arrow (browser nav).
		if (event.defaultPrevented || $modalStore.length) return;
		if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
		const target = event.target as HTMLElement | null;
		const tag = target?.tagName ?? '';
		if (target?.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(tag)) return;
		// Arrows in a focused tablist (tab switch) or dialog belong to it, not to us.
		if (target?.closest?.('[role="tablist"], [role="dialog"]')) return;
		if (event.key === 'ArrowLeft' && siblings.previous) {
			event.preventDefault();
			go(siblings.previous);
		} else if (event.key === 'ArrowRight' && siblings.next) {
			event.preventDefault();
			go(siblings.next);
		}
	}
</script>

<svelte:window onkeydown={onKeydown} />

{#if siblings.previous || siblings.next}
	<div class="flex gap-2" data-testid="finding-siblings-nav">
		<button
			type="button"
			class="btn preset-filled-primary-500"
			disabled={!siblings.previous}
			onclick={() => go(siblings.previous)}
		>
			<i class="fa-solid fa-arrow-left mr-2" aria-hidden="true"></i>{m.previous()}
		</button>
		<button
			type="button"
			class="btn preset-filled-primary-500"
			disabled={!siblings.next}
			onclick={() => go(siblings.next)}
		>
			{m.next()}<i class="fa-solid fa-arrow-right ml-2" aria-hidden="true"></i>
		</button>
	</div>
{/if}
