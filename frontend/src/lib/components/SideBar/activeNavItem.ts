interface NavEntry {
	href?: string;
}

/**
 * The entry the current page belongs to: the one with the longest path that is the page itself
 * or a parent of it, so `/applied-controls/<id>` belongs to `/applied-controls`.
 */
export function findActiveNavItem<T extends NavEntry>(items: T[], url: URL): T | undefined {
	let best: T | undefined;
	let bestPath = '';
	for (const item of items) {
		if (!item.href) continue;
		const [path, query] = item.href.split('?');
		// `/` is a parent of every page, so it only matches itself.
		const pathMatches =
			url.pathname === path || (path !== '/' && url.pathname.startsWith(path + '/'));
		const queryMatches = [...new URLSearchParams(query)].every(
			([key, value]) => url.searchParams.get(key) === value
		);
		if (!pathMatches || !queryMatches) continue;
		// The deepest path wins. For the same path, an item with a matching query is more specific.
		if (path.length > bestPath.length || (path === bestPath && query)) {
			best = item;
			bestPath = path;
		}
	}
	return best;
}
