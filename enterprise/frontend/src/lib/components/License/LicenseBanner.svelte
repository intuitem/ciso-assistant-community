<script lang="ts">
	import MarkdownRenderer from '#lib/components/MarkdownRenderer.svelte';
	import { formatDateOrDateTime } from '#lib/utils/datetime.js';
	import { m } from '#paraglide/messages.js';
	import { getLocale } from '#paraglide/runtime.js';

	interface Props {
		licenseStatus: Record<string, any>;
		notifyDays: string | number;
		message: string;
	}

	let { licenseStatus, notifyDays, message }: Props = $props();

	const aboutToExpire = $derived(
		licenseStatus?.status === 'active' &&
			(licenseStatus?.in_grace_period || licenseStatus?.days_left <= notifyDays)
	);
</script>

{#if licenseStatus?.status === 'expired'}
	<aside class="preset-tonal-warning text-center w-full items-center py-2">
		{m.licenseExpiredMessage()}
		{#if message}
			<MarkdownRenderer content={message} class="text-center" />
		{/if}
	</aside>
{:else if aboutToExpire}
	<aside class="preset-tonal-warning text-center w-full items-center py-2">
		{#if licenseStatus.in_grace_period}
			{m.licenseGracePeriodMessage({
				date: formatDateOrDateTime(licenseStatus.grace_period_end, getLocale()) ?? ''
			})}
		{:else if licenseStatus.days_left === 0}
			{m.licenseExpiresToday()}
		{:else if licenseStatus.days_left === 1}
			{m.licenseExpiresTomorrow()}
		{:else}
			{m.licenseExpiresInDays({ days_left: licenseStatus.days_left })}
		{/if}
		{#if message}
			<MarkdownRenderer content={message} class="text-center" />
		{/if}
	</aside>
{/if}
