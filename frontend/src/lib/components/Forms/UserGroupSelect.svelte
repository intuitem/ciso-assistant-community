<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import { formFieldProxy } from 'sveltekit-superforms';
	import AutocompleteSelect from './AutocompleteSelect.svelte';
	import DomainTreeLevel from './DomainTreeLevel.svelte';
	import type { CacheLock } from '#lib/utils/types.js';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { fetchAllByIds, fetchAllPages } from '#lib/utils/pagination.js';
	import { m } from '#paraglide/messages.js';

	// The user groups that give access. The form shows them as chips; a dialog
	// picks them as on any access screen: the domain first, then the roles to
	// give on it. A group is a domain and a role, and every domain times every
	// role is not a list to browse (10,000 domains and 12 roles are 120,000
	// groups): the domain is found in the tree, loaded a level at a time, or by
	// a search on the server, and its dozen groups are shown as toggles. A
	// domain's group for a role is created on first use, so the groups of a
	// domain also hold the ones not created yet, under the id
	// `<domain id>:<role id>`: ticking one asks the backend for the group. The
	// field's value stays a list of group ids.
	//
	// A native dialog, not the modal store: that store shows one modal at a
	// time, and this field also sits in forms that are themselves modals.

	interface Group {
		id: string;
		name: string;
		folder?: { id: string; str: string };
	}
	interface Domain {
		id: string;
		name: string;
		path?: { str: string }[];
	}

	interface Props {
		form: any;
		field?: string;
		label?: string;
		helpText?: string;
		disabled?: boolean;
		/** Lists the groups that exist, with no domain step: for a third party,
		 * who only joins the respondent groups of its workspaces. */
		flat?: boolean;
		cacheLock?: CacheLock;
		cachedValue?: any[] | undefined;
	}

	let {
		form,
		field = 'user_groups',
		label = m.userGroups(),
		helpText = undefined,
		disabled = false,
		flat = false,
		cacheLock = undefined,
		cachedValue = $bindable()
	}: Props = $props();

	const SEARCH_PAGE = 20;
	const toastStore = getToastStore();
	// svelte-ignore state_referenced_locally
	const { value, errors } = formFieldProxy(form, field);
	// svelte-ignore state_referenced_locally
	const testId = `form-input-${field.replaceAll('_', '-')}`;

	const ids = $derived<string[]>(Array.isArray($value) ? $value.map(String) : []);
	// An array field reports its own errors under `_errors`, beside per-item ones.
	const fieldErrors = $derived<string[]>(
		($errors as { _errors?: string[] } | undefined)?._errors ??
			(Array.isArray($errors) ? $errors : [])
	);
	// What is known of the groups in the value. An id that stays unknown is a
	// group the user may not see: it is kept in the value and only counted.
	let known = $state<Record<string, Group>>({});
	let hydrated = $state(false);
	const hiddenCount = $derived(hydrated ? ids.filter((id) => !known[id]).length : 0);

	let dialog = $state<HTMLDialogElement>();
	let opened = $state(false);
	let query = $state('');
	let results = $state<Domain[]>([]);
	let resultCount = $state(0);
	let globalDomain = $state<Domain | null>(null);
	let current = $state<Domain | null>(null);
	let choices = $state<Group[]>([]);
	let loadingChoices = $state(false);
	let busy = $state(false);

	const searching = $derived(query.trim().length > 0);
	const domainLabel = (domain: Domain) =>
		[...(domain.path ?? []).map((step) => step.str), domain.name].join(' / ');
	const roleLabel = (group: Group) =>
		current && group.name.startsWith(`${current.name} - `)
			? group.name.slice(current.name.length + 3)
			: group.name;
	const globalMatches = $derived(
		Boolean(globalDomain?.name.toLowerCase().includes(query.trim().toLowerCase()))
	);

	function fail(reason?: unknown) {
		toastStore.trigger({
			message: typeof reason === 'string' ? safeTranslate(reason) : m.anErrorOccurred(),
			preset: 'error'
		});
	}

	// Ids already looked up. One that comes back unknown is a group the user may
	// not see: it stays in the value and in the hidden count, and is not asked
	// for again, or every answer would trigger the next request.
	const lookedUp = new Set<string>();
	const toLookUp = () => ids.filter((id) => !known[id] && !lookedUp.has(id));

	async function hydrate() {
		const missing = untrack(toLookUp);
		if (missing.length > 0) {
			missing.forEach((id) => lookedUp.add(id));
			try {
				const rows = await fetchAllByIds<Group>(fetch, '/user-groups/autocomplete', missing);
				if (rows.length > 0) {
					known = { ...known, ...Object.fromEntries(rows.map((row) => [String(row.id), row])) };
				}
			} catch {
				// Not an answer: the next change of the value asks again.
				missing.forEach((id) => lookedUp.delete(id));
				fail();
			}
		}
		hydrated = true;
	}

	let searchRun = 0;
	async function searchDomains() {
		const run = ++searchRun;
		const term = query.trim();
		if (!term) return;
		const params = new URLSearchParams({
			content_type: 'DO',
			limit: String(SEARCH_PAGE),
			search: term
		});
		try {
			const res = await fetch(`/folders/autocomplete?${params}`);
			if (run !== searchRun) return;
			if (!res.ok) return fail();
			const data = await res.json();
			results = data.results ?? [];
			resultCount = data.count ?? results.length;
		} catch {
			if (run === searchRun) fail();
		}
	}

	let searchTimer: ReturnType<typeof setTimeout> | undefined;
	function onSearchInput() {
		clearTimeout(searchTimer);
		searchTimer = setTimeout(searchDomains, 200);
	}

	// Only the latest pick fills the pane and ends its loading state: an earlier
	// one that answers late, even for the same domain, must do neither.
	let pickRun = 0;
	async function pick(domain: Domain) {
		const run = ++pickRun;
		current = domain;
		choices = [];
		loadingChoices = true;
		try {
			const rows = await fetchAllPages<Group>(
				fetch,
				`/user-groups?folder=${domain.id}&include_uncreated=true`
			);
			if (run === pickRun) choices = rows;
		} catch {
			if (run === pickRun) fail();
		} finally {
			if (run === pickRun) loadingChoices = false;
		}
	}

	async function toggle(choice: Group) {
		if (busy || disabled) return;
		if (ids.includes(choice.id)) {
			$value = ids.filter((id) => id !== choice.id);
			return;
		}
		let group = choice;
		if (choice.id.includes(':')) {
			// Not created yet: the id names the domain and the role to ask for.
			const [folder, role] = choice.id.split(':');
			busy = true;
			try {
				const res = await fetch(`/folders/${folder}/iam-groups`, {
					method: 'POST',
					headers: { 'Content-Type': 'application/json' },
					body: JSON.stringify({ role })
				});
				const body = await res.json().catch(() => ({}));
				if (!res.ok) return fail(body?.error ?? body?.role);
				group = body;
				choices = choices.map((other) => (other.id === choice.id ? group : other));
			} catch {
				return fail();
			} finally {
				busy = false;
			}
		}
		known = { ...known, [group.id]: group };
		$value = [...ids, group.id];
	}

	function remove(id: string) {
		if (!disabled) $value = ids.filter((other) => other !== id);
	}

	async function open(group?: Group) {
		if (disabled) return;
		opened = true;
		dialog?.showModal();
		if (!globalDomain) {
			const global = await fetch('/folders/autocomplete?content_type=GL&limit=1')
				.then((res) => (res.ok ? res.json() : { results: [] }))
				.catch(() => ({ results: [] }));
			globalDomain = global.results?.[0] ?? null;
		}
		if (group?.folder) pick({ id: group.folder.id, name: group.folder.str });
	}

	function close() {
		dialog?.close();
	}

	$effect(() => {
		cachedValue = ids.length > 0 ? ids : undefined;
	});
	$effect(() => {
		// A value set from outside (form reset, cache) may name groups not known yet.
		if (hydrated && toLookUp().length > 0) hydrate();
	});

	onMount(async () => {
		if (flat) return;
		// Not awaited: the lock only resolves where a form cache exists. A cached
		// value names groups the effect above then looks up.
		cacheLock?.promise.then((cached) => {
			if (Array.isArray(cached) && cached.length > 0) $value = cached;
		});
		await hydrate();
	});
</script>

{#snippet chips(inDialog: boolean)}
	<ul class="flex flex-wrap gap-1" data-testid={inDialog ? undefined : 'user-group-chips'}>
		{#each ids.filter((id) => known[id]) as id (id)}
			{@const group = known[id]}
			<li
				class="chip bg-surface-300-700 text-surface-900-100 flex items-center gap-1"
				data-testid={inDialog ? 'user-group-picked' : 'user-group-chip'}
			>
				<button
					type="button"
					class="text-left"
					{disabled}
					title={m.iamGroupsShowDomainRoles()}
					onclick={() =>
						inDialog
							? group.folder && pick({ id: group.folder.id, name: group.folder.str })
							: open(group)}>{group.name}</button
				>
				{#if !disabled}
					<button
						type="button"
						aria-label={m.iamGroupsRemove({ group: group.name })}
						title={m.iamGroupsRemove({ group: group.name })}
						onclick={() => remove(id)}
					>
						<i class="fa-solid fa-xmark" aria-hidden="true"></i>
					</button>
				{/if}
			</li>
		{/each}
		{#if hiddenCount > 0}
			<li class="chip preset-tonal-surface flex items-center gap-1">
				<i class="fa-solid fa-eye-slash" aria-hidden="true"></i>
				{m.hiddenLinksCount({ count: hiddenCount })}
			</li>
		{/if}
	</ul>
{/snippet}

{#snippet domainRow(domain: Domain)}
	<li role="none">
		<button
			type="button"
			role="option"
			aria-selected={current?.id === domain.id}
			aria-label={domainLabel(domain)}
			class="w-full flex items-center gap-1.5 px-1.5 py-1 text-left rounded text-sm {current?.id ===
			domain.id
				? 'bg-indigo-100 dark:bg-indigo-900 text-indigo-700 dark:text-indigo-300'
				: 'text-surface-700-300 hover:bg-indigo-50 dark:hover:bg-indigo-950'}"
			onclick={() => pick(domain)}
		>
			<i class="fa-solid fa-folder flex-shrink-0 text-xs text-surface-500" aria-hidden="true"></i>
			<span class="truncate">
				{#each domain.path ?? [] as step}
					<span class="text-surface-600-400">{step.str} / </span>
				{/each}{domain.name}
			</span>
		</button>
	</li>
{/snippet}

{#if flat}
	<AutocompleteSelect
		{form}
		multiple
		optionsEndpoint="user-groups"
		lazy
		{field}
		pathField="path"
		{cacheLock}
		bind:cachedValue
		{label}
		{helpText}
		{disabled}
	/>
{:else}
	<div class="flex flex-col gap-1">
		<span class="text-sm font-semibold" id="{testId}-label">{label}</span>
		{#each fieldErrors as error}
			<p class="text-error-500 text-xs font-medium">{safeTranslate(error)}</p>
		{/each}
		<div
			class="control flex flex-wrap items-center gap-2"
			role="group"
			aria-labelledby="{testId}-label"
			data-testid={testId}
		>
			{#each ids as id}
				<input type="hidden" name={field} value={id} />
			{/each}
			{#if ids.length === 0}
				<!-- As AutocompleteSelect does: an empty list must still reach the write action. -->
				<input type="hidden" name="__empty_arrays" value={field} />
			{/if}

			{#if ids.length > 0}
				{@render chips(false)}
			{/if}
			{#if !disabled}
				<button
					type="button"
					class="btn btn-sm preset-outlined-surface-500"
					data-testid="user-groups-open"
					onclick={() => open()}
				>
					<i class="fa-solid fa-plus mr-1" aria-hidden="true"></i>{m.iamGroupsPick()}
				</button>
			{/if}

			<!-- Escape must close this dialog only: the app's modal host listens on the
			     window and would close the form behind it as well. Enter in the search
			     must not submit that form. -->
			<dialog
				bind:this={dialog}
				class="fixed inset-0 m-auto w-[92vw] max-w-4xl h-[80vh] rounded-2xl bg-surface-50-950 text-surface-950-50 shadow-2xl border border-surface-200-800 p-0 overflow-hidden backdrop:bg-black/40"
				aria-labelledby="{testId}-dialog-title"
				data-testid="user-groups-dialog"
				onclose={() => (opened = false)}
				onkeydown={(event) => {
					if (event.key === 'Escape') event.stopPropagation();
					if (event.key === 'Enter' && (event.target as HTMLElement).tagName === 'INPUT')
						event.preventDefault();
				}}
			>
				{#if opened}
					<div class="flex flex-col h-full">
						<div
							class="flex items-center justify-between px-5 py-3 border-b border-surface-200-800"
						>
							<h3 class="text-lg font-bold" id="{testId}-dialog-title">{label}</h3>
							<button
								type="button"
								class="flex items-center justify-center w-8 h-8 rounded-lg hover:bg-surface-200-800 text-surface-600-400"
								aria-label={m.close()}
								onclick={close}
							>
								<i class="fa-solid fa-xmark" aria-hidden="true"></i>
							</button>
						</div>

						<div class="px-5 py-2 border-b border-surface-200-800 min-h-11">
							{#if ids.length > 0}
								{@render chips(true)}
							{:else}
								<span class="text-sm text-surface-600-400">{m.iamGroupsNonePicked()}</span>
							{/if}
						</div>

						<div class="grid grid-cols-1 md:grid-cols-2 flex-1 min-h-0">
							<div class="flex flex-col gap-2 p-4 min-h-0 border-r border-surface-200-800">
								<input
									type="search"
									class="input"
									placeholder={m.iamGroupsSearchDomain()}
									aria-label={m.iamGroupsSearchDomain()}
									autocomplete="off"
									data-testid="user-groups-domain-search"
									bind:value={query}
									oninput={onSearchInput}
								/>
								<div class="flex-1 min-h-0 overflow-y-auto" data-testid="user-groups-domains">
									{#if searching}
										<ul class="list-none m-0 p-0" role="listbox" aria-label={m.domains()}>
											{#if globalDomain && globalMatches}
												{@render domainRow(globalDomain)}
											{/if}
											{#each results as domain (domain.id)}
												{@render domainRow(domain)}
											{:else}
												{#if !globalMatches}
													<li class="px-2 py-1 text-sm text-surface-600-400">
														{m.iamGroupsNoDomainMatch()}
													</li>
												{/if}
											{/each}
											{#if resultCount > results.length}
												<li class="px-2 py-1 text-xs text-surface-600-400">
													{m.iamGroupsMoreDomains({ count: resultCount })}
												</li>
											{/if}
										</ul>
									{:else}
										{#if globalDomain}
											<ul class="list-none m-0 p-0 pl-5" role="listbox" aria-label={m.domains()}>
												{@render domainRow(globalDomain)}
											</ul>
										{/if}
										<DomainTreeLevel selected={current?.id ?? null} onSelect={pick} />
									{/if}
								</div>
							</div>

							<div
								class="flex flex-col gap-2 p-4 min-h-0 overflow-y-auto"
								data-testid="user-groups-roles"
							>
								{#if current}
									<span class="text-sm font-semibold"
										>{m.iamGroupsRolesOn({ domain: domainLabel(current) })}</span
									>
									<div class="flex flex-wrap gap-1">
										{#each choices as choice (choice.id)}
											{@const on = ids.includes(choice.id)}
											<button
												type="button"
												class="btn btn-sm {on
													? 'preset-filled-primary-500'
													: 'preset-outlined-surface-500'}"
												aria-pressed={on}
												disabled={busy}
												onclick={() => toggle(choice)}
											>
												{#if on}<i class="fa-solid fa-check mr-1" aria-hidden="true"
													></i>{/if}{roleLabel(choice)}
											</button>
										{:else}
											<span class="text-sm text-surface-600-400">
												{loadingChoices ? m.loading() : m.iamGroupsNoneOnDomain()}
											</span>
										{/each}
									</div>
								{:else}
									<span class="text-sm text-surface-600-400">{m.iamGroupsPickDomain()}</span>
								{/if}
							</div>
						</div>

						<div class="flex justify-end px-5 py-3 border-t border-surface-200-800">
							<button
								type="button"
								class="btn preset-filled-primary-500"
								data-testid="user-groups-done"
								onclick={close}>{m.done()}</button
							>
						</div>
					</div>
				{/if}
			</dialog>
		</div>
		{#if helpText}
			<p class="text-sm text-surface-600-400 whitespace-pre-line">{helpText}</p>
		{/if}
	</div>
{/if}
