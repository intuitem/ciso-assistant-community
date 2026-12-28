import { render, screen } from '@testing-library/svelte';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { page } from '$app/state';
import AssetPage from './asset-assessments/[id=uuid]/action-plan/+page.svelte';
import { load as loadAsset } from './asset-assessments/[id=uuid]/action-plan/+page.server';
import BiaPage from './business-impact-analysis/[id=uuid]/action-plan/+page.svelte';
import { load as loadBia } from './business-impact-analysis/[id=uuid]/action-plan/+page.server';

const tables = vi.hoisted(() => {
	window.matchMedia ??= (() => ({ matches: false })) as unknown as typeof window.matchMedia;
	return [] as string[];
});
vi.mock('#lib/components/ModelTable/ModelTable.svelte', () => ({
	default: (_: unknown, props: { baseEndpoint: string }) => tables.push(props.baseEndpoint)
}));

const folder = { id: 'folder-1', str: 'Domain' };
const bia = {
	id: 'bia-1',
	name: 'Analysis',
	version: '1.0',
	perimeter: { id: 'perimeter-1', str: 'Domain/Perimeter' },
	folder
};
const asset = { id: 'asset-1', str: 'Server', bia: { id: 'bia-1', name: 'Analysis' }, folder };

// Like the backend: a record is only found under its own address.
const backend = (records: Record<string, unknown>) =>
	vi.fn(async (address: string) => {
		const path = Object.keys(records).find((key) => address.endsWith(`/api/${key}`));
		return path
			? Response.json(records[path])
			: Response.json({ detail: 'No match.' }, { status: 404 });
	});

const open = async (load: unknown, Page: unknown, id: string, records: Record<string, unknown>) => {
	page.params = { id };
	const data = await (load as (event: unknown) => Promise<unknown>)({
		fetch: backend(records),
		params: { id }
	});
	render(Page as typeof BiaPage, { data } as never);
};

const href = (name: string) => screen.getByRole('link', { name }).getAttribute('href');
const links = () => screen.getAllByRole('link').map((link) => link.textContent?.trim());

beforeEach(() => {
	tables.length = 0;
});

describe('action plan of a business impact analysis', () => {
	const address = 'resilience/business-impact-analysis/bia-1/';

	it('lists the controls of the analysis', async () => {
		await open(loadBia, BiaPage, 'bia-1', { [address]: bia });

		expect(href('Domain/Perimeter')).toBe('/perimeters/perimeter-1/');
		expect(href('Analysis - 1.0')).toBe('/business-impact-analysis/bia-1/');
		expect(tables).toEqual(['/applied-controls?business_impact_analyses=bia-1']);
		expect(href('Flash mode')).toContain('flash-mode?business_impact_analyses=bia-1&');
	});

	it('names the domain when there is no perimeter', async () => {
		await open(loadBia, BiaPage, 'bia-1', { [address]: { ...bia, perimeter: null } });

		expect(href('Domain')).toBe('/folders/folder-1/');
	});

	it.each([
		['perimeter', { ...bia, perimeter: {} }, ['Domain', 'Analysis - 1.0', 'Flash mode']],
		['domain', { ...bia, perimeter: {}, folder: {} }, ['Analysis - 1.0', 'Flash mode']]
	])('leaves out a %s the user cannot view', async (_, record, names) => {
		await open(loadBia, BiaPage, 'bia-1', { [address]: record });

		expect(links()).toEqual(names);
		expect(screen.queryByText(/Perimeter:/)).toBeNull();
	});

	it('shows no dash without a version', async () => {
		await open(loadBia, BiaPage, 'bia-1', { [address]: { ...bia, version: null } });

		expect(href('Analysis')).toBe('/business-impact-analysis/bia-1/');
	});

	it('answers 404 for an unknown analysis', async () => {
		await expect(open(loadBia, BiaPage, 'other', {})).rejects.toMatchObject({ status: 404 });
	});
});

describe('action plan of an asset assessment', () => {
	it('lists the controls of the assessment', async () => {
		await open(loadAsset, AssetPage, 'asset-1', { 'resilience/asset-assessments/asset-1/': asset });

		expect(href('Analysis')).toBe('/business-impact-analysis/bia-1/');
		expect(href('Server')).toBe('/asset-assessments/asset-1/');
		expect(tables).toEqual(['/applied-controls?asset_assessments=asset-1']);
		expect(href('Flash mode')).toContain('flash-mode?asset_assessments=asset-1&');
	});

	it('leaves out an analysis the user cannot view', async () => {
		await open(loadAsset, AssetPage, 'asset-1', {
			'resilience/asset-assessments/asset-1/': { ...asset, bia: {} }
		});

		expect(links()).toEqual(['Server', 'Flash mode']);
		expect(screen.queryByText(/Business Impact Analysis:/)).toBeNull();
	});

	it('answers 404 for an unknown assessment', async () => {
		await expect(open(loadAsset, AssetPage, 'other', {})).rejects.toMatchObject({ status: 404 });
	});
});
