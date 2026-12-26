<script lang="ts">
	import DetailView from '#lib/components/DetailView/DetailView.svelte';
	import StakeholderCriticalityWidget from '#lib/components/EbiosRM/StakeholderCriticalityWidget.svelte';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import CommentsPanel from '#lib/components/CommentsPanel/CommentsPanel.svelte';
	import TierCard from '#lib/components/DetailView/TierCard.svelte';
	import VulnerabilitySummaryCard from '#lib/components/DetailView/VulnerabilitySummaryCard.svelte';
	import { getModalStore, type ModalStore } from '#lib/components/Modals/stores.js';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { openEntityPicker } from '#lib/utils/entityPicker.js';
	import IamGroupRolePicker from '#lib/components/Forms/IamGroupRolePicker.svelte';
	import { canPerformAction } from '#lib/utils/access-control.js';
	import { refreshAll } from '$app/navigation';
	import type { PageData, ActionData } from './$types';
	import { page } from '$app/state';
	import { m } from '#paraglide/messages.js';

	interface Props {
		data: PageData;
		form: ActionData;
	}

	let { data, form }: Props = $props();

	const modalStore: ModalStore = getModalStore();
	const toastStore = getToastStore();

	// User-group membership is the reverse side of User.user_groups. Managing it from
	// the group's detail page PATCHes the group's `users` field — gated by
	// change_usergroup on the group's folder — so a domain manager can add/remove
	// members without write access on the (Global-scoped) User object.
	const canManageMembers = $derived(
		Boolean(
			data.model.name === 'usergroup' &&
			canPerformAction({
				user: page.data.user,
				action: 'change',
				model: 'usergroup',
				domain: data.data.folder?.id ?? data.data.folder ?? page.data.user.root_folder_id
			})
		)
	);

	// A domain's group for a role is created on first use, so the domain page
	// gives a role directly: pick the role, then the people. The backend applies
	// the same right as above, on the domain.
	const canGiveRoles = $derived(
		Boolean(
			data.model.name === 'folder' &&
			data.data.content_type === 'DOMAIN' &&
			canPerformAction({
				user: page.data.user,
				action: 'change',
				model: 'usergroup',
				domain: data.data.id
			})
		)
	);

	function addMembers(
		groupId: string = data.data.id,
		subtitle: string = data.data.name ?? data.data.str
	): void {
		const scopeFilters = { exclude_user_groups: groupId };
		openEntityPicker(modalStore, {
			title: m.addMembers(),
			subtitle,
			confirmLabel: m.addMembers(),
			kinds: [
				{
					key: 'users',
					label: m.users(),
					endpoint: 'users',
					labelField: 'email',
					secondaryField: 'str',
					activeField: 'is_active',
					scopeFilters
				},
				{
					key: 'teams',
					label: m.teams(),
					icon: 'fa-solid fa-people-group',
					endpoint: 'teams',
					secondaryField: 'folder.str',
					scopeFilters: { ...scopeFilters, editable: 'true' }
				}
			],
			async onConfirm(ids: string[], kind?: string) {
				if (!ids.length) return;
				const teams = kind === 'teams';
				const res = await fetch(`/user-groups/${groupId}/add-members`, {
					method: 'POST',
					headers: { 'Content-Type': 'application/json' },
					body: JSON.stringify(teams ? { teams: ids } : { users: ids })
				});
				if (!res.ok) {
					const body = await res.json().catch(() => ({}));
					toastStore.trigger({
						message:
							typeof body?.error === 'string' ? safeTranslate(body.error) : m.anErrorOccurred(),
						background: 'preset-filled-error-500'
					});
					// Throw so the picker keeps the selection and surfaces the failure
					// instead of closing as if it succeeded.
					throw new Error('Failed to add members');
				}
				await refreshAll();
				toastStore.trigger({
					message: teams ? m.teamsAdded() : m.membersAdded(),
					background: 'preset-filled-success-500'
				});
			}
		});
	}
</script>

{#if canManageMembers}
	<div class="flex items-center justify-end mb-4">
		<button
			type="button"
			class="btn preset-filled-primary-500"
			data-testid="add-members-button"
			onclick={() => addMembers()}
		>
			<i class="fa-solid fa-user-plus mr-2"></i>{m.addMembers()}
		</button>
	</div>
{/if}

{#if canGiveRoles}
	<div class="flex items-center justify-end mb-4" data-testid="domain-give-role">
		<IamGroupRolePicker
			folderId={data.data.id}
			actionLabel={m.addMembers()}
			onGroup={(group) => addMembers(group.id, group.name)}
		/>
	</div>
{/if}

{#if data.model.name === 'fearedevent'}
	<div class="flex items-center justify-between mb-4">
		<Anchor
			breadcrumbAction="push"
			href={`/ebios-rm/${data.data.ebios_rm_study.id}`}
			class="flex items-center space-x-2 text-primary-800-200 hover:text-primary-600-400"
		>
			<i class="fa-solid fa-arrow-left"></i>
			<p>{m.goBackToEbiosRmStudy()}</p>
		</Anchor>
	</div>
{/if}

{#if data.urlModel === 'users' && data.data?.is_third_party}
	<!-- Same notice as on the edit page: the flag itself sits behind "view more". -->
	<p
		class="card preset-tonal-warning p-3 mb-2 text-sm flex gap-2"
		data-testid="third-party-user-notice"
	>
		<i class="fa-solid fa-handshake mt-0.5"></i>
		<span>{m.userIsThirdPartyNotice()}</span>
	</p>
{/if}

{#if data.urlModel === 'stakeholders'}
	<DetailView {data}>
		{#snippet widgets()}
			<StakeholderCriticalityWidget stakeholder={data.data} />
		{/snippet}
	</DetailView>
{:else if data.urlModel === 'entities' || data.urlModel === 'solutions'}
	<DetailView {data}>
		{#snippet widgets()}
			<TierCard object={data.data} urlModel={data.urlModel} />
		{/snippet}
	</DetailView>
{:else if data.urlModel === 'vulnerabilities'}
	<!-- Severity, status, SLA state and dates live in the summary card, not the field list. -->
	<DetailView
		{data}
		showAllFields
		exclude={[
			'severity',
			'status',
			'state',
			'published_date',
			'detected_at',
			'eta',
			'due_date',
			'remediated_at'
		]}
	>
		{#snippet widgets()}
			<VulnerabilitySummaryCard vulnerability={data.data} />
		{/snippet}
	</DetailView>
{:else if data.urlModel === 'users' && data.data?.is_third_party}
	<!-- A third party is never created by just-in-time provisioning nor made a
	     superuser. IdP groups and SCIM status stay shown: SSO is a possible
	     configuration, and leftovers from before the no-sync rule must be visible. -->
	<DetailView {data} exclude={['is_jit_provisioned', 'is_superuser']} />
{:else}
	<DetailView {data} />
{/if}

{#if data.model.name === 'finding' && page.data?.featureflags?.comments}
	<div class="mt-4">
		<CommentsPanel parentType="finding" parentId={data.data.id} />
	</div>
{/if}

{#if data.model.name == 'requirementmappingset' && data.data.frameworks_available}
	<div class="card my-4 p-4 bg-surface-50-950">
		<span class="bg-purple-700 text-white px-2 py-1 rounded-sm text-sm font-semibold">new</span><a
			class="ml-2 hover:text-purple-700"
			href={`/experimental/mapping/${data.data.id}`}>{m.viewOnGraphExplorer()}</a
		>
	</div>
{/if}
