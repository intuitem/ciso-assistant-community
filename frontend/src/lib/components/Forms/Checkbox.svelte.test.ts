import { fireEvent, render, waitFor } from '@testing-library/svelte';
import { writable } from 'svelte/store';
import { expect, it, vi } from 'vitest';
import Checkbox from './Checkbox.svelte';

vi.mock('sveltekit-superforms', () => ({
	formFieldProxy: () => ({
		value: writable(false),
		errors: writable(undefined),
		constraints: writable(undefined)
	})
}));

it.each(['checkbox', 'switch'] as const)('clicking the label toggles the %s', async (component) => {
	const onChange = vi.fn();
	const { getByText } = render(Checkbox, {
		field: 'is_main',
		label: 'Main purpose',
		form: {} as never,
		checkboxComponent: component,
		onChange
	});
	await fireEvent.click(getByText('Main purpose'));
	await waitFor(() => expect(onChange).toHaveBeenCalledExactlyOnceWith(true));
});
