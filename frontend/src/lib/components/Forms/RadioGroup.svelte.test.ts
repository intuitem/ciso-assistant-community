import { fireEvent, render, screen } from '@testing-library/svelte';
import { describe, expect, it, vi } from 'vitest';
import RadioGroup from './RadioGroup.svelte';

const props = {
	possibleOptions: [
		{ id: 'no', label: 'No' },
		{ id: 'yes', label: 'Yes' }
	],
	field: 'result',
	key: 'id',
	labelKey: 'label',
	initialValue: 'no'
};

describe('RadioGroup', () => {
	it('keeps its choices reachable by keyboard and screen reader', async () => {
		const onChange = vi.fn();
		const { container } = render(RadioGroup, { ...props, onChange });
		const radios = screen.getAllByRole<HTMLInputElement>('radio');
		expect(radios.map((radio) => radio.checked)).toEqual([true, false]);
		// `visibility: hidden` takes an input out of the tab order and the accessibility tree.
		expect(container.querySelector('input.invisible')).toBeNull();
		await fireEvent.click(screen.getByRole('radio', { name: 'Yes' }));
		expect(onChange).toHaveBeenCalledWith('yes');
	});

	it('chooses on a click without taking the focus', async () => {
		const onChange = vi.fn();
		render(RadioGroup, { ...props, onChange });
		// The focus would come with the default action of the label. A cancelled event returns false.
		expect(await fireEvent.click(screen.getByText('Yes'))).toBe(false);
		expect(onChange).toHaveBeenCalledExactlyOnceWith('yes');
		expect(screen.getByRole<HTMLInputElement>('radio', { name: 'Yes' }).checked).toBe(true);
		expect(document.activeElement).toBe(document.body);
	});

	it('is a named group', () => {
		const { unmount } = render(RadioGroup, { ...props, label: 'Trust' });
		expect(screen.getByRole('radiogroup', { name: 'Trust' })).toBeTruthy();
		unmount();
		render(RadioGroup, { ...props, ariaLabel: 'Result' });
		expect(screen.getByRole('radiogroup', { name: 'Result' })).toBeTruthy();
	});
});
