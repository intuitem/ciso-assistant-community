<script lang="ts">
	import { navData } from '#lib/components/SideBar/navData.js';

	import SideBarItem from '#lib/components/SideBar/SideBarItem.svelte';
	import SideBarCategory from '#lib/components/SideBar/SideBarCategory.svelte';
	import { Accordion } from '@skeletonlabs/skeleton-svelte';
	import { page } from '$app/state';
	import { untrack } from 'svelte';
	import { ADVANCED_ENTRIES, canSeeNavItem } from '#lib/components/SideBar/navVisibility.js';
	import { findActiveNavItem } from '#lib/components/SideBar/activeNavItem.js';
	import { driverInstance, fullMenu } from '#lib/utils/stores.js';
	import { m } from '#paraglide/messages.js';

	const user = page.data.user;

	const items = navData.items
		.map((item) => ({
			...item,
			// Shared with the command palette so the two cannot offer different sets of pages.
			items: item.items.filter((subItem) => canSeeNavItem(subItem, user))
		}))
		.filter((item) => item.items.length > 0); // Filter out items with no sub-items

	import { lastAccordionItem } from '#lib/utils/stores.js';
	interface Props {
		sideBarVisibleItems: Record<string, boolean>;
	}

	let { sideBarVisibleItems }: Props = $props();

	const visibleItems = $derived(
		items
			.filter((item) => sideBarVisibleItems?.[item.name] !== false)
			.flatMap((item) =>
				item.items
					.filter((subItem) => sideBarVisibleItems?.[subItem.name] !== false)
					.map((subItem) => ({ name: subItem.name, href: subItem.href, section: item.name }))
			)
	);
	const activeItem = $derived(findActiveNavItem(visibleItems, page.url));

	const isBeginner = $derived(page.data.user?.preferences?.ui?.experience === 'new');
	const hasAdvanced = $derived(visibleItems.some(({ name }) => ADVANCED_ENTRIES.includes(name)));
	const shownItems = $derived(
		isBeginner && !$fullMenu
			? {
					...sideBarVisibleItems,
					// The current page always keeps its entry.
					...Object.fromEntries(
						ADVANCED_ENTRIES.filter((name) => name !== activeItem?.name).map((name) => [
							name,
							false
						])
					)
				}
			: sideBarVisibleItems
	);

	// Open the section holding the current page, e.g. after jumping there from the command palette.
	$effect(() => {
		const section = activeItem?.href === '/' ? undefined : activeItem?.section;
		// Read the URL so that a navigation within a collapsed section opens it again.
		void page.url.href;
		untrack(() => {
			if (section && !$lastAccordionItem.includes(section)) $lastAccordionItem = [section];
		});
	});

	function handleValueChange(details: { value: string[] }) {
		$lastAccordionItem = details.value;
		setTimeout(() => {
			$driverInstance?.moveNext();
		}, 0);
	}
</script>

<nav class="grow scrollbar">
	<Accordion
		value={$lastAccordionItem}
		onValueChange={handleValueChange}
		collapsible
		class="space-y-4"
	>
		{#each items as item}
			{#if shownItems && shownItems[item.name] !== false && item.items.some((subItem) => shownItems[subItem.name] !== false)}
				<Accordion.Item value={item.name} id={item.name.toLowerCase().replace(' ', '-')}>
					<Accordion.ItemTrigger class="flex w-full items-center cursor-pointer">
						<SideBarCategory {item} />
						<Accordion.ItemIndicator
							class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90 text-primary-700-300"
						>
							<svg
								xmlns="http://www.w3.org/2000/svg"
								width="14px"
								height="14px"
								viewBox="0 0 448 512"
								fill="currentColor"
							>
								<path
									d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
								/>
							</svg>
						</Accordion.ItemIndicator>
					</Accordion.ItemTrigger>
					<Accordion.ItemContent class="space-y-2">
						<SideBarItem
							item={item.items}
							sideBarVisibleItems={shownItems}
							activeHref={activeItem?.href}
						/>
					</Accordion.ItemContent>
				</Accordion.Item>
			{/if}
		{/each}
	</Accordion>
	{#if isBeginner && hasAdvanced}
		<button
			type="button"
			class="mt-4 w-full px-4 py-2 text-left rtl:text-right text-sm text-surface-600-400 hover:underline cursor-pointer"
			aria-expanded={$fullMenu}
			data-testid="sidebar-full-menu"
			onclick={() => ($fullMenu = !$fullMenu)}
		>
			{$fullMenu ? m.showLess() : m.showMore()}
		</button>
	{/if}
</nav>
