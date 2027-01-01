import { render } from '@testing-library/svelte';
import { get, writable } from 'svelte/store';
import { afterEach, describe, expect, it, vi } from 'vitest';
import EvidenceForm from './EvidenceForm.svelte';

vi.mock('#paraglide/messages.js', () => {
	const messages: object = new Proxy(
		{},
		{
			has: (_, key) => typeof key === 'string' && key !== 'then',
			get: (_, key) => {
				if (typeof key !== 'string' || key === 'then') return undefined;
				if (key === 'm') return messages;
				return (params?: Record<string, unknown>) =>
					params ? `${key} ${Object.values(params).join(' ')}` : key;
			}
		}
	);
	return messages;
});

// Capture the FileInput props; the native input wiring itself is covered by
// the component and would only add jsdom FileList/DataTransfer plumbing here.
const fileInputProps = vi.hoisted(() => ({ latest: undefined as Record<string, any> | undefined }));

vi.mock('../FileInput.svelte', () => ({
	default: (_anchor: unknown, props: Record<string, any>) => {
		fileInputProps.latest = props;
	}
}));

// svelte-multiselect reads prefers-reduced-motion at import; jsdom has no matchMedia.
vi.hoisted(() => {
	window.matchMedia = ((query: string) => ({
		matches: false,
		media: query,
		onchange: null,
		addEventListener: () => {},
		removeEventListener: () => {},
		addListener: () => {},
		removeListener: () => {},
		dispatchEvent: () => false
	})) as typeof window.matchMedia;
});

afterEach(() => {
	fileInputProps.latest = undefined;
	vi.unstubAllGlobals();
});

async function renderForm(initialName: string) {
	vi.stubGlobal(
		'fetch',
		vi.fn(async () => ({ ok: true, json: async () => [] }))
	);
	const form = {
		form: writable({ name: initialName, folder: 'folder-id', attachment: null }),
		errors: writable({}),
		constraints: writable({}),
		tainted: writable({})
	};
	render(EvidenceForm, {
		props: {
			form: form as never,
			model: { selectOptions: { status: [] } } as never,
			context: 'create'
		}
	});
	return form;
}

async function chooseFile(filename: string) {
	const onChange = fileInputProps.latest?.onchange;
	expect(onChange).toBeTypeOf('function');
	onChange({
		currentTarget: {
			files: [new File(['content'], filename, { type: 'application/pdf' })]
		}
	});
}

describe('EvidenceForm attachment name proposal', () => {
	it('prefills an empty name from the filename without its extension', async () => {
		const form = await renderForm('');
		await chooseFile('report.v2.pdf');
		expect(get(form.form).name).toBe('report.v2');
	});

	it('replaces a whitespace-only name', async () => {
		const form = await renderForm('   ');
		await chooseFile('report.v2.pdf');
		expect(get(form.form).name).toBe('report.v2');
	});

	it('never replaces a name the user typed', async () => {
		const form = await renderForm('My typed name');
		await chooseFile('report.v2.pdf');
		expect(get(form.form).name).toBe('My typed name');
	});

	it('keeps a proposed name that was edited, then typed again', async () => {
		const form = await renderForm('');
		await chooseFile('report.pdf');
		form.form.update((data) => ({ ...data, name: 'other' }));
		form.form.update((data) => ({ ...data, name: 'report' }));
		await chooseFile('archive.pdf');
		expect(get(form.form).name).toBe('report');
	});

	it('proposes nothing for a blank filename stem', async () => {
		const form = await renderForm('');
		await chooseFile('   .pdf');
		expect(get(form.form).name).toBe('');
	});

	it('follows the new file while the name is still the proposed one', async () => {
		const form = await renderForm('');
		await chooseFile('report.v2.pdf');
		expect(get(form.form).name).toBe('report.v2');
		await chooseFile('archive.tar.gz');
		expect(get(form.form).name).toBe('archive.tar');
	});
});
