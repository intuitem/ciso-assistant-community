<script lang="ts">
	import type { DataHandler } from '@vincjo/datatables/remote';
	import { page } from '$app/state';
	import { m } from '#paraglide/messages.js';
	import { afterNavigate, goto } from '$app/navigation';
	import { tableStates } from '#lib/utils/stores.js';
	import { breadcrumbs } from '#lib/utils/breadcrumbs.js';
	interface Props {
		handler: DataHandler;
		URLModel: string;
		scrollTarget?: HTMLElement;
		/** Mirror the page number in the URL (standalone tables only) */
		syncToUrl?: boolean;
	}

	let { handler, URLModel, scrollTarget, syncToUrl = false }: Props = $props();

	const pageNumber = handler.getPageNumber();
	const rowsPerPage = handler.getRowsPerPage();
	const pageCount = handler.getPageCount();
	const pages = handler.getPages({ ellipsis: true });

	const setPage = (value: 'previous' | 'next' | number) => {
		handler.setPage(value);
		$tableStates[page.url.pathname] = {
			pageNumber: $pageNumber,
			rowsPerPage: $rowsPerPage as number
		};
		if (syncToUrl) {
			const url = new URL(page.url.href);
			url.searchParams.set('page', $pageNumber.toString());
			if (url.href !== page.url.href) {
				goto(url, { shallow: true, replace: true, state: page.state });
			}
			const fullPath = url.pathname + url.search;
			const hrefPattern = new RegExp(`^/${URLModel}(\\?.*)?$`);
			if (hrefPattern.test(fullPath)) {
				breadcrumbs.updateCrumb(hrefPattern, { href: fullPath });
			}
		}
		handler.invalidate();
		scrollTarget?.scrollIntoView({ behavior: 'smooth', block: 'start' });
	};

	afterNavigate(({ shallow, type }) => {
		if (shallow && type === 'goto') return;
		if (!page.url) return;

		const parsed = parseInt(page.url.searchParams.get('page') ?? '1');
		const newPageNumber = Number.isFinite(parsed) && parsed > 0 ? parsed : 1;
		// The handler already fetches on mount; re-fetch only when the URL asks for a
		// different page, or every table loads twice on load and on every navigation.
		if (newPageNumber === $pageNumber) return;

		setTimeout(() => {
			handler.setPage(newPageNumber);
			handler.invalidate();
		}, 300);
	});
</script>

<section class="flex">
	<button
		type="button"
		disabled={$pageNumber === 1}
		class:disabled={$pageNumber === 1}
		onclick={() => setPage('previous')}
	>
		{m.previous()}
	</button>
	{#if $pages === undefined}
		<button type="button" onclick={() => setPage($pageNumber)}>
			{$pageNumber}
		</button>
	{:else}
		{#each $pages as page}
			<button
				type="button"
				class:not-current={$pageNumber !== page}
				class:active={$pageNumber === page}
				class:ellipse={page === null}
				onclick={() => setPage(page)}
			>
				{page ?? '...'}
			</button>
		{/each}
	{/if}
	<span class="page-total">/ {$pageCount || 1}</span>
	<button
		type="button"
		disabled={$pageNumber === $pageCount}
		class:disabled={$pageNumber === $pageCount}
		onclick={() => setPage('next')}
	>
		{m.next()}
	</button>
</section>

<style>
	.page-total {
		display: none;
	}
	button {
		background: inherit;
		height: 32px;
		width: 32px;
		color: var(--color-surface-600-400);
		cursor: pointer;
		font-size: 13px;
		margin: 0;
		padding: 0;
		transition: background-color 0.2s;
		line-height: 32px;
		border: 1px solid var(--color-surface-200-800);
		border-right: none;
		outline: none;
	}
	button:first-child {
		border-radius: 4px 0 0 4px;
		width: auto;
		min-width: 72px;
	}
	button:last-child {
		border-right: 1px solid var(--color-surface-200-800);
		border-radius: 0 4px 4px 0;
		width: auto;
		min-width: 72px;
	}
	button:not(.active):hover {
		background: var(--color-surface-100-900);
	}
	button.ellipse:hover {
		background: inherit;
		cursor: default;
	}
	button.active {
		background: var(--color-surface-100-900);
		font-weight: bold;
		cursor: default;
	}
	button.disabled:hover {
		background: inherit;
		cursor: default;
	}
	/* Below md: compact pager (previous, current / total, next) with 44px targets. */
	@media screen and (width < 48rem) {
		section {
			width: 100%;
			max-width: 100%;
			justify-content: center;
			overflow-x: auto;
		}
		.not-current {
			display: none;
		}
		.page-total {
			display: inline-block;
			min-width: 44px;
			height: 44px;
			line-height: 44px;
			padding: 0 8px 0 2px;
			font-size: 13px;
			text-align: left;
			color: var(--color-surface-600-400);
			border-top: 1px solid var(--color-surface-200-800);
			border-bottom: 1px solid var(--color-surface-200-800);
		}
		button {
			height: 44px;
			min-width: 44px;
			line-height: 44px;
		}
		button:first-child,
		button:last-child {
			min-width: 44px;
			padding: 0 10px;
		}
		button.active {
			border-right: none;
			text-align: right;
		}
	}
</style>
