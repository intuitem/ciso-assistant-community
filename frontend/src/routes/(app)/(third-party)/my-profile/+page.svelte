<script lang="ts">
	import { page } from '$app/state';
	import { m } from '#paraglide/messages.js';
	import { toCamelCase } from '#lib/utils/locales.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { getLocale } from '#paraglide/runtime.js';
	import { formatDate } from '#lib/utils/datetime.js';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import { canPerformAction } from '#lib/utils/access-control.js';
	import type { PageData } from './$types';

	// leader / deputy / member -> teamLeader / teamDeputy / teamMember
	const roleLabel = (role: string) =>
		safeTranslate(`team${role.charAt(0).toUpperCase()}${role.slice(1)}`);

	function filterUserData() {
		const filtered = {};
		const filter = ['id', 'is_active'];
		const sortedKeys = ['last_name', 'first_name', 'email', 'date_joined'];

		sortedKeys.forEach((key) => {
			if (!filter.includes(key) && Object.prototype.hasOwnProperty.call(page.data.user, key)) {
				const str = toCamelCase(key);
				if (key === 'date_joined')
					filtered[str] = formatDate(new Date(page.data.user[key]), true, getLocale());
				else filtered[str] = page.data.user[key];
			}
		});

		return filtered;
	}

	const user = page.data.user;
	const canEditObject: boolean = canPerformAction({
		user,
		action: 'change',
		model: 'user',
		domain: user.root_folder_id
	});

	interface Props {
		data: PageData;
	}

	let { data }: Props = $props();

	const userGroups = $derived(
		[...(data.currentUser?.user_groups ?? []), ...(data.currentUser?.team_user_groups ?? [])]
			.filter((group, index, all) => all.findIndex((g) => g.id === group.id) === index)
			.sort((a, b) => a.str.localeCompare(b.str))
	);
</script>

<div class="flex flex-col bg-surface-50-950 card shadow-lg p-4 space-y-4">
	<div class="flex flex-row items-center justify-between">
		<h1 class="text-xl font-semibold">
			{data.currentUser.first_name}
			{data.currentUser.last_name}
		</h1>
		<div>
			{#if user.is_local}
				<Anchor href="my-profile/change-password" class="btn preset-filled-primary-500 h-fit"
					><i class="fa-solid fa-key mr-2"></i>{m.changePassword()}</Anchor
				>
			{/if}
			{#if canEditObject}
				<Anchor
					href="/users/{data.currentUser.id}/edit?next=/my-profile"
					class="btn preset-filled-primary-500 h-fit"
					><i class="fa-solid fa-pen-to-square mr-2"></i>{m.edit()}</Anchor
				>
			{/if}
			<Anchor href="my-profile/settings" class="btn preset-filled-primary-500 h-fit"
				><i class="fa-solid fa-sliders mr-2"></i>{m.settings()}</Anchor
			>
		</div>
	</div>
	<div class="flex flex-row w-full space-x-2">
		<div class="flex flex-col w-1/2 card bg-surface-50-950 p-2 space-y-4">
			{#each Object.entries(filterUserData()) as [label, value]}
				<div class="flex flex-col">
					<p class="font-semibold text-sm">{safeTranslate(label)}</p>
					<p class="text-sm">{value}</p>
				</div>
			{/each}
		</div>
		<div class="flex flex-col w-1/2 space-y-2">
			<div class="flex flex-col card bg-surface-50-950 p-2 space-y-4">
				<h2 class="text-xl mb-1 font-semibold">{m.myUserGroups()}</h2>
				<div class="overflow-auto space-y-2">
					{#each userGroups as group}
						<div class="flex flex-row items-center">
							{#if group.builtin}
								<span class="badge preset-tonal-primary mr-2">{m.builtin()}</span>
							{/if}
							<p class="font-semibold text-sm">
								{group.str}
							</p>
						</div>
					{/each}
				</div>
			</div>
			<div class="flex flex-col card bg-surface-50-950 p-2 space-y-4">
				<h2 class="text-xl mb-1 font-semibold">{m.myTeams()}</h2>
				<div class="overflow-auto space-y-2">
					{#each data.teams ?? [] as team}
						<div class="flex flex-row items-center gap-2">
							<span class="badge preset-tonal-secondary">{roleLabel(team.role)}</span>
							<p class="font-semibold text-sm">{team.str}</p>
							{#if team.folder}
								<span class="text-xs text-surface-600-400">{team.folder.str}</span>
							{/if}
						</div>
					{:else}
						<p class="text-sm text-surface-600-400">{m.noTeams()}</p>
					{/each}
				</div>
			</div>
		</div>
	</div>
</div>
