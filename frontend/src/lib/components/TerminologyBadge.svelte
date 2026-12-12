<script lang="ts">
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

	const luminance = (hex: string) => {
		const [r, g, b] = [1, 3, 5].map((i) => {
			const c = parseInt(hex.slice(i, i + 2), 16) / 255;
			return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
		});
		return 0.2126 * r + 0.7152 * g + 0.0722 * b;
	};
	// White text only when it contrasts more than near-black (#020617, surface-950).
	const lightText = (hex: string) => {
		const l = luminance(hex);
		return 1.05 / (l + 0.05) > (l + 0.05) / (luminance('#020617') + 0.05);
	};
</script>

{#if name}
	<span
		class="badge inline-block max-w-64 truncate {color
			? lightText(color)
				? 'text-white'
				: 'text-surface-950'
			: 'bg-surface-100-900 text-surface-600-400'} {_class}"
		style={color ? `background-color: ${color}` : undefined}
		title={label}
	>
		{label}
	</span>
{/if}
