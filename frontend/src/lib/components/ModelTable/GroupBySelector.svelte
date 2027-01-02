<script lang="ts">
	import { Popover } from '@skeletonlabs/skeleton-svelte';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { m } from '#paraglide/messages.js';

	interface Props {
		fields: { key: string; label: string }[];
		value: string[];
		onChange: (value: string[]) => void;
	}

	let { fields, value, onChange }: Props = $props();

	let open = $state(false);
	const labelOf = (key: string) =>
		safeTranslate(fields.find((field) => field.key === key)?.label ?? key);
</script>

{#snippet select(
	id: string,
	label: string,
	current: string,
	options: Props['fields'],
	change: (key: string) => void
)}
	<label class="block text-sm space-y-1" for={id}>
		<span>{label}</span>
		<select
			{id}
			class="select text-sm"
			value={current}
			onchange={(e) => change(e.currentTarget.value)}
		>
			<option value="">{m.none()}</option>
			{#each options as option (option.key)}
				<option value={option.key}>{safeTranslate(option.label)}</option>
			{/each}
		</select>
	</label>
{/snippet}

<Popover
	{open}
	onOpenChange={(e) => (open = e.open)}
	positioning={{ placement: 'bottom-end' }}
	autoFocus={false}
	onPointerDownOutside={() => (open = false)}
	closeOnInteractOutside={true}
>
	<Popover.Trigger
		class="btn border h-9 inline-flex items-center {value.length > 0
			? 'preset-tonal-primary border-primary-300-700'
			: 'preset-tonal-surface border-surface-300'}"
		title={m.groupBy()}
		aria-label={[m.groupBy(), value.map(labelOf).join(' / ')].join(' ').trim()}
		data-testid="group-by-button"
	>
		<i class="fa-solid fa-layer-group"></i>
		{#if value.length > 0}
			<span class="text-xs ml-2">{value.map(labelOf).join(' / ')}</span>
		{/if}
	</Popover.Trigger>
	<Popover.Positioner class="z-50!">
		<Popover.Content
			class="card p-3 bg-surface-50-950 w-64 shadow-lg space-y-3 border border-surface-200-800"
		>
			{#if open}
				{@render select('group-by', m.groupBy(), value[0] ?? '', fields, (key) =>
					onChange(key ? [key, ...value.slice(1).filter((other) => other !== key)] : [])
				)}
				{#if value.length > 0}
					{@render select(
						'then-by',
						m.thenBy(),
						value[1] ?? '',
						fields.filter((field) => field.key !== value[0]),
						(key) => onChange(key ? [value[0], key] : [value[0]])
					)}
				{/if}
			{/if}
		</Popover.Content>
	</Popover.Positioner>
</Popover>
