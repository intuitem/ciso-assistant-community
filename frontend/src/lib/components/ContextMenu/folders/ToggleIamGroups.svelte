<script lang="ts">
	import { page } from '$app/state';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { m } from '#paraglide/messages.js';
	import type { DataHandler } from '@vincjo/datatables/remote';
	import { ContextMenu } from 'bits-ui';
	import { getFlash } from 'sveltekit-flash-message';

	/**
	 * Switch a domain's IAM groups on or off in one click. Domains only: Global
	 * always has its groups, and the other folders have none. Switching them off
	 * is refused while one of them is in use: the backend's reason is shown.
	 */
	interface Props {
		row: any;
		handler: DataHandler;
	}

	let { row, handler }: Props = $props();
	const flash = getFlash(page);

	// The backend names its reason under the field, as a text or as a list of texts.
	function refusalReason(body: any): string | undefined {
		const reason = [body?.create_iam_groups].flat()[0];
		return typeof reason === 'string' && reason ? reason : undefined;
	}

	const isDomain = $derived(row?.meta?.content_type === 'DOMAIN');
	const enabled = $derived(Boolean(row?.meta?.create_iam_groups));

	async function toggle() {
		try {
			const res = await fetch(`/folders/${row?.meta?.id}/create_iam_groups`, {
				method: 'PATCH',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ create_iam_groups: !enabled })
			});
			if (!res.ok) {
				const reason = refusalReason(await res.json().catch(() => null));
				flash.set({
					type: 'error',
					message: reason
						? safeTranslate(reason)
						: m.errorUpdatingObject({ object: m.domain().toLowerCase() })
				});
				return;
			}
			flash.set({
				type: 'success',
				message: m.successfullyUpdatedObject({ object: m.domain().toLowerCase() })
			});
			handler.invalidate();
		} catch (error) {
			flash.set({
				type: 'error',
				message: m.errorUpdatingObject({ object: m.domain().toLowerCase() })
			});
			console.error('Error toggling IAM groups:', error);
		}
	}
</script>

{#if isDomain}
	<ContextMenu.Item
		class="flex h-10 select-none items-center rounded-base py-3 pl-3 pr-1.5 text-sm font-medium outline-hidden ring-0! ring-transparent! data-highlighted:bg-muted cursor-pointer"
		onclick={toggle}
	>
		<div class="flex items-center">
			<i class="fa-solid {enabled ? 'fa-users-slash' : 'fa-users'} mr-2 text-surface-500"></i>
			{enabled ? m.iamGroupsRemove() : m.createIamGroups()}
		</div>
	</ContextMenu.Item>
{/if}
