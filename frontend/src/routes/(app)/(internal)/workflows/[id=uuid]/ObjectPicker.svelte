<script lang="ts">
	import { onDestroy } from 'svelte';
	import AutocompleteSelect from '#lib/components/Forms/AutocompleteSelect.svelte';
	import { defaults, superForm, type SuperForm } from 'sveltekit-superforms';
	import { zod4 as zod } from 'sveltekit-superforms/adapters';
	import { z } from 'zod';

	interface Props {
		/** Form field name, also the input id: unique per picker on a page. */
		field: string;
		/** Searched server-side: users and actors run to tens of thousands. */
		endpoint: 'users' | 'users?is_approver=true' | 'actors' | 'teams';
		value?: string;
		/** Append mode: hand each pick over, then clear the picker. */
		onPick?: (id: string) => void;
		onChange?: () => void;
	}

	// No fallback: a fresh create step has no FK key yet, and bind:value={undefined}
	// throws against a fallback (props_invalid_value).
	let { field, endpoint, value = $bindable(), onPick, onChange }: Props = $props();

	let picks = $state(0);
	let pickPending = false;

	// AutocompleteSelect needs a SuperForm: one-field, client-only.
	const schema = z.object({ [field]: z.string().nullable().optional() });
	const form = superForm(defaults({ [field]: (onPick ? null : value) || null }, zod(schema)), {
		dataType: 'json',
		taintedMessage: false,
		SPA: true,
		validators: zod(schema)
	});
	// Runs inside AutocompleteSelect's value-writing effect: writing state from
	// here (the canvas, the reset) loops it, so hand the change off a tick later.
	const unsubscribe = form.form.subscribe((v) => {
		const next = (v?.[field] as string | null | undefined) ?? '';
		if (onPick) {
			if (!next || pickPending) return;
			pickPending = true;
			queueMicrotask(() => {
				pickPending = false;
				onPick(next);
				form.form.update((f) => ({ ...f, [field]: null }), { taint: false });
				// Back to its initial null, which it ignores: remount to clear the chip.
				picks += 1;
			});
			return;
		}
		if (next !== (value ?? '')) {
			queueMicrotask(() => {
				value = next;
				onChange?.();
			});
		}
	});
	onDestroy(unsubscribe);

	// Outside changes flow back into the picker.
	$effect(() => {
		if (onPick) return;
		const next = value || null;
		form.form.update((v) => (v[field] === next ? v : { ...v, [field]: next }), {
			taint: false
		});
	});

	const pickerForm = form as unknown as SuperForm<Record<string, unknown>>;
</script>

{#key picks}
	<AutocompleteSelect
		form={pickerForm}
		{field}
		optionsEndpoint={endpoint}
		optionsLabelField={endpoint.startsWith('users') ? 'email' : 'str'}
		lazy
		nullable
		portalDropdown
	/>
{/key}
