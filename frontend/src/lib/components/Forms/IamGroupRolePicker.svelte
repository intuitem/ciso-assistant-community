<script lang="ts">
	import { onMount } from 'svelte';
	import { m } from '#paraglide/messages.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { fetchAllPages } from '#lib/utils/pagination.js';

	// A domain's IAM groups are created on first use: this picks a domain and a
	// role, and asks the backend for the group that gives that role there.

	interface RoleChoice {
		role: string;
		name: string;
		user_group: string | null;
	}

	interface Props {
		/** The domain to give a role on. Left out, the user picks one. */
		folderId?: string;
		actionLabel?: string;
		disabled?: boolean;
		/** Receives the group that gives the chosen role on the chosen domain. */
		onGroup: (group: Record<string, any>) => void | Promise<void>;
		/** Set once the roles of the domain are known: false when none can be given. */
		available?: boolean;
	}

	let {
		folderId = undefined,
		actionLabel = m.add(),
		disabled = false,
		onGroup,
		available = $bindable(false)
	}: Props = $props();

	let domains: Record<string, any>[] = $state([]);
	let domainId = $state('');
	let roles: RoleChoice[] = $state([]);
	let roleId = $state('');
	let notice = $state('');
	// The roles could not be loaded: offers to ask again for the same domain.
	let loadFailed = $state(false);
	let busy = $state(false);
	let loadedFor = '';

	const domainLabel = (domain: Record<string, any>) =>
		[...(domain.path ?? []).map((step: { str: string }) => step.str), domain.name].join(' / ');

	async function loadRoles(id: string) {
		loadedFor = id;
		roles = [];
		roleId = '';
		notice = '';
		loadFailed = false;
		available = false;
		if (!id) return;
		try {
			const res = await fetch(`/folders/${id}/iam-groups`);
			if (loadedFor !== id) return;
			if (res.ok) {
				roles = await res.json();
				available = roles.length > 0;
			} else if (res.status === 403) {
				notice = m.iamGroupsNoRightOnDomain();
			} else {
				loadFailed = true;
			}
		} catch {
			if (loadedFor === id) loadFailed = true;
		}
		if (loadFailed) notice = m.anErrorOccurred();
	}

	$effect(() => {
		const id = folderId ?? domainId;
		if (id !== loadedFor) loadRoles(id);
	});

	onMount(async () => {
		if (folderId) return;
		try {
			domains = await fetchAllPages(fetch, '/folders?content_type=DO&ordering=name');
		} catch {
			notice = m.anErrorOccurred();
		}
	});

	async function give() {
		const id = folderId ?? domainId;
		if (!id || !roleId || busy) return;
		busy = true;
		notice = '';
		try {
			const res = await fetch(`/folders/${id}/iam-groups`, {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ role: roleId })
			});
			const body = await res.json().catch(() => ({}));
			if (!res.ok) {
				const reason = body?.error ?? body?.role;
				notice = typeof reason === 'string' ? safeTranslate(reason) : m.anErrorOccurred();
				return;
			}
			roles = roles.map((choice) =>
				choice.role === roleId ? { ...choice, user_group: body.id } : choice
			);
			await onGroup(body);
		} catch {
			notice = m.anErrorOccurred();
		} finally {
			busy = false;
		}
	}
</script>

<div class="flex flex-wrap items-center gap-2" data-testid="iam-group-role-picker">
	{#if !folderId}
		<select
			class="select w-auto max-w-xs"
			bind:value={domainId}
			aria-label={m.domain()}
			data-testid="iam-group-domain"
			{disabled}
		>
			<option value="">{m.domain()}</option>
			{#each domains as domain (domain.id)}
				<option value={domain.id}>{domainLabel(domain)}</option>
			{/each}
		</select>
	{/if}
	<select
		class="select w-auto max-w-xs"
		bind:value={roleId}
		aria-label={m.role()}
		data-testid="iam-group-role"
		disabled={disabled || roles.length === 0}
	>
		<option value="">{m.role()}</option>
		{#each roles as choice (choice.role)}
			<option value={choice.role}>{choice.name}</option>
		{/each}
	</select>
	<button
		type="button"
		class="btn preset-tonal-primary"
		data-testid="iam-group-give-role"
		disabled={disabled || busy || !roleId}
		onclick={give}
	>
		{actionLabel}
	</button>
	{#if notice}
		<span class="text-sm text-error-500 w-full" role="alert">
			{notice}
			{#if loadFailed}
				<button type="button" class="underline ml-1" onclick={() => loadRoles(folderId ?? domainId)}
					>{m.retry()}</button
				>
			{/if}
		</span>
	{/if}
</div>
