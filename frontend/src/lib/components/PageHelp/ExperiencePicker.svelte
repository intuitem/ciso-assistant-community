<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import type { Experience } from '#lib/utils/page-help.js';

	interface Props {
		value?: Experience;
		disabled?: boolean;
		onselect: (value: Experience) => void;
	}

	let { value, disabled = false, onselect }: Props = $props();

	const options: { value: Experience; label: string; help: string }[] = [
		{ value: 'new', label: m.experienceNew(), help: m.experienceNewHelp() },
		{ value: 'basics', label: m.experienceBasics(), help: m.experienceBasicsHelp() },
		{ value: 'expert', label: m.experienceExpert(), help: m.experienceExpertHelp() }
	];
</script>

<div class="grid gap-2 sm:grid-cols-3" role="group" aria-label={m.experienceQuestion()}>
	{#each options as option (option.value)}
		<button
			type="button"
			{disabled}
			aria-pressed={value === option.value}
			data-testid="experience-{option.value}"
			onclick={() => onselect(option.value)}
			class="flex flex-col gap-1 rounded-lg border-2 px-3.5 py-2.5 text-left transition-colors cursor-pointer disabled:opacity-60 {value ===
			option.value
				? 'border-indigo-600 bg-violet-50 dark:border-indigo-400 dark:bg-indigo-950'
				: 'border-surface-200-800 bg-surface-50-950 hover:border-indigo-300 dark:hover:border-indigo-700'}"
		>
			<span class="text-sm font-semibold">{option.label}</span>
			<span class="text-xs text-surface-600-400">{option.help}</span>
		</button>
	{/each}
</div>
