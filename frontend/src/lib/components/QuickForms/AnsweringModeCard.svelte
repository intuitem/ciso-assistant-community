<script lang="ts">
	import { refreshAll } from '$app/navigation';
	import { page } from '$app/state';
	import { getToastStore } from '#lib/components/Toast/stores.js';
	import { canPerformActionOnObject } from '#lib/utils/access-control.js';
	import { m } from '#paraglide/messages.js';

	let { quickForm }: { quickForm: Record<string, any> } = $props();

	const toastStore = getToastStore();
	let busy = $state(false);
	let chosen = $derived(quickForm.answering_mode);

	const canEdit = $derived(
		canPerformActionOnObject({
			user: page.data.user,
			action: 'change',
			model: 'quickform',
			object: quickForm
		})
	);

	const instanceMode = $derived(
		page.data.settings?.quick_form_answering_mode === 'modern'
			? m.answeringModeModern()
			: m.answeringModeClassic()
	);

	const modes = [
		{
			value: 'classic',
			label: m.answeringModeClassic(),
			pros: [
				m.answeringModeClassicPro1(),
				m.answeringModeClassicPro2(),
				m.answeringModeClassicPro3()
			],
			cons: [m.answeringModeClassicCon1(), m.answeringModeClassicCon2()]
		},
		{
			value: 'modern',
			label: m.answeringModeModern(),
			pros: [m.answeringModeModernPro1(), m.answeringModeModernPro2(), m.answeringModeModernPro3()],
			cons: [m.answeringModeModernCon1(), m.answeringModeModernCon2()]
		}
	];

	async function save() {
		busy = true;
		const ok = await fetch(`/quick-forms/${quickForm.id}/answering-mode`, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ answering_mode: chosen })
		})
			.then((res) => res.ok)
			.catch(() => false);
		if (ok) await refreshAll();
		else {
			chosen = quickForm.answering_mode;
			toastStore.trigger({ message: m.anErrorOccurred(), background: 'preset-filled-error-500' });
		}
		busy = false;
	}
</script>

<form class="space-y-3" data-testid="answering-mode">
	<div>
		<h3 class="font-semibold">{m.answeringMode()}</h3>
		<p class="text-sm text-surface-600-400">{m.answeringModeHelpText()}</p>
	</div>
	<fieldset class="grid gap-3 xl:grid-cols-2" disabled={busy || !canEdit}>
		<legend class="sr-only">{m.answeringMode()}</legend>
		<label
			class="flex cursor-pointer items-center gap-2 rounded-lg border border-surface-200-800 p-4 font-semibold has-checked:border-primary-500 has-checked:ring-1 has-checked:ring-primary-500 has-disabled:cursor-default xl:col-span-2"
		>
			<input
				type="radio"
				class="radio"
				name="answering_mode"
				value=""
				bind:group={chosen}
				onchange={save}
			/>
			{m.answeringModeInstanceDefault({ mode: instanceMode })}
		</label>
		{#each modes as mode (mode.value)}
			<label
				class="block cursor-pointer rounded-lg border border-surface-200-800 p-4 text-sm has-checked:border-primary-500 has-checked:ring-1 has-checked:ring-primary-500 has-disabled:cursor-default"
			>
				<span class="flex items-center gap-2 text-base font-semibold">
					<input
						type="radio"
						class="radio"
						name="answering_mode"
						value={mode.value}
						bind:group={chosen}
						onchange={save}
					/>
					{mode.label}
				</span>
				<ul class="mt-3 space-y-1.5">
					{#each mode.pros as text (text)}
						<li class="flex gap-2">
							<i class="fa-solid fa-check mt-1 text-xs text-success-600-400"></i>{text}
						</li>
					{/each}
					{#each mode.cons as text (text)}
						<li class="flex gap-2">
							<i class="fa-solid fa-minus mt-1 text-xs text-warning-600-400"></i>{text}
						</li>
					{/each}
				</ul>
			</label>
		{/each}
	</fieldset>
</form>
