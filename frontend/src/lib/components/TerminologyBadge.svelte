<script lang="ts">
	import { isDark } from '#lib/utils/helpers.js';
	import { safeTranslate } from '#lib/utils/i18n.js';

	interface Props {
		name: string | null | undefined;
		hexcolor?: string | null;
		class?: string;
		translate?: boolean;
	}

	let { name, hexcolor, class: _class = '', translate = true }: Props = $props();

	// Colours come from the database and reach inline styles: only bare hex gets through.
	const HEX = /^#[0-9a-fA-F]{6}$/;
	let label = $derived(translate ? safeTranslate(name ?? '') : (name ?? ''));
	let color = $derived(hexcolor && HEX.test(hexcolor) ? hexcolor : '');
</script>

{#if name}
	<span
		class="badge inline-block max-w-64 truncate {color
			? isDark(color)
				? 'text-white'
				: 'text-surface-950'
			: 'bg-surface-100-900 text-surface-600-400'} {_class}"
		style={color ? `background-color: ${color}` : undefined}
		title={label}
	>
		{label}
	</span>
{/if}
