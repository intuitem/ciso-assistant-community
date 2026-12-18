import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

function jsonResponse(body: unknown, ok = true, status = 200) {
	return {
		ok,
		status,
		statusText: ok ? 'OK' : 'Server Error',
		json: async () => body
	} as unknown as Response;
}

function paged(rows: Record<string, unknown>[], pageSize: number) {
	return (offset: number) => {
		const results = rows.slice(offset, offset + pageSize);
		return {
			count: rows.length,
			next: offset + results.length < rows.length ? 'ignored' : null,
			previous: null,
			results
		};
	};
}

describe('loadObjectReferenceFilterOptions', () => {
	beforeEach(() => {
		vi.resetModules();
	});

	afterEach(() => {
		vi.unstubAllGlobals();
	});

	it('loads every page of folders and labels', async () => {
		const folders = paged(
			Array.from({ length: 5 }, (_, i) => ({ id: `f${i}`, str: `Folder ${i}` })),
			2
		);
		const labels = paged(
			Array.from({ length: 3 }, (_, i) => ({ id: `l${i}`, label: `Label ${i}` })),
			2
		);
		vi.stubGlobal(
			'fetch',
			vi.fn(async (input: string | URL | Request) => {
				const url = String(input);
				const offset = Number(new URL(url, 'http://x').searchParams.get('offset') ?? 0);
				return jsonResponse(url.startsWith('/folders') ? folders(offset) : labels(offset));
			})
		);
		// Fresh module instance so the module-level cache starts empty.
		const { loadObjectReferenceFilterOptions } = await import('./object-reference-filters');
		const options = await loadObjectReferenceFilterOptions();
		expect(options.folders.map((folder) => folder.id)).toEqual(['f0', 'f1', 'f2', 'f3', 'f4']);
		expect(options.labels.map((label) => label.id)).toEqual(['l0', 'l1', 'l2']);
	});

	it('retries after a failed load instead of caching the failure', async () => {
		let failed = false;
		const fetchMock = vi.fn(async (input: string | URL | Request) => {
			const url = String(input);
			if (url.startsWith('/folders') && !failed) {
				failed = true;
				return jsonResponse({}, false, 500);
			}
			return jsonResponse(
				url.startsWith('/folders')
					? { count: 1, next: null, results: [{ id: 'f0', str: 'Folder 0' }] }
					: { count: 1, next: null, results: [{ id: 'l0', label: 'Label 0' }] }
			);
		});
		vi.stubGlobal('fetch', fetchMock);
		// Fresh module instance so the module-level cache starts empty.
		const { loadObjectReferenceFilterOptions } = await import('./object-reference-filters');
		await expect(loadObjectReferenceFilterOptions()).rejects.toThrow('500');
		const options = await loadObjectReferenceFilterOptions();
		expect(options.folders.map((folder) => folder.id)).toEqual(['f0']);
		expect(options.labels.map((label) => label.id)).toEqual(['l0']);
		expect(fetchMock.mock.calls.length).toBeGreaterThan(2);
	});
});
