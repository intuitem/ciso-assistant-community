import { expect, test, type Page } from '@playwright/test';

async function openList(page: Page) {
	await page.goto('/applied-controls');
	await expect(page).toHaveURL(/\/applied-controls$/); // not redirected to /login
	await page.locator('body[data-hydrated="true"]').waitFor();
	await page.getByTestId('tablerow-detail-button').first().waitFor();
}

test('rows are cards with their own menu button below lg only', async ({ page }) => {
	const { width } = page.viewportSize()!;
	await openList(page);
	const row = page.locator('tbody tr').first();
	const small = width < 1024;
	await expect(row).toHaveCSS('display', small ? 'block' : 'table-row');
	await expect(row.getByTestId('card-fields-toggle')).toBeVisible({ visible: small });
	await expect(row.getByTestId('tablerow-menu-button')).toBeVisible({ visible: small });
});

test('the list and the creation form fit the width of the screen', async ({ page }) => {
	const { width } = page.viewportSize()!;
	await openList(page);
	const overflow = await page.evaluate(
		() => document.documentElement.scrollWidth - document.documentElement.clientWidth
	);
	expect(overflow).toBeLessThanOrEqual(0);

	await page.getByTestId('add-button').first().click();
	const save = page.getByTestId('save-button');
	await save.scrollIntoViewIfNeeded();
	await expect(save).toBeInViewport({ ratio: 0.99 });
	const fields = page.locator('.modal-backdrop :is(input, textarea, select, button)');
	const outside = await fields.evaluateAll(
		(els, vw) =>
			els.filter((el) => {
				const box = el.getBoundingClientRect();
				return el.checkVisibility() && box.width > 1 && (box.left < -1 || box.right > vw + 1);
			}).length,
		width
	);
	expect(outside).toBe(0);
});

test('an option of a choice list is one text, large enough for a finger', async ({ page }) => {
	await page.goto('/assets');
	await page.locator('body[data-hydrated="true"]').waitFor();
	await page.getByTestId('add-button').first().click();
	const owner = page.getByTestId('modal-component').getByTestId('form-input-owner');
	await owner.scrollIntoViewIfNeeded();
	await owner.locator('input[autocomplete]').click();
	const option = page.locator('ul.options > li').filter({ visible: true }).first();
	await expect(option).toHaveCSS('display', 'list-item'); // the kind and the name are one text
	if (page.viewportSize()!.width < 1024)
		expect((await option.boundingBox())!.height).toBeGreaterThanOrEqual(44);
});

test.describe('cards', () => {
	test.skip(({ viewport }) => (viewport?.width ?? 0) >= 1024, 'below lg only');

	test('a card opens and closes its remaining fields', async ({ page }) => {
		await openList(page);
		const card = page.locator('tbody tr').first();
		const toggle = card.getByTestId('card-fields-toggle');
		const visibleFields = () =>
			card
				.locator('td')
				.evaluateAll((cells) => cells.filter((cell) => cell.checkVisibility()).length);

		await expect(toggle).toHaveAttribute('aria-expanded', 'false');
		const before = await visibleFields();
		await toggle.click();
		await expect(toggle).toHaveAttribute('aria-expanded', 'true');
		expect(await visibleFields()).toBeGreaterThan(before);
		await toggle.click();
		await expect(toggle).toHaveAttribute('aria-expanded', 'false');
		expect(await visibleFields()).toBe(before);
		await expect(page).toHaveURL(/\/applied-controls$/); // the row link did not fire
	});

	test('the choices of the last filter show in the popover', async ({ page }) => {
		await page.goto('/folders'); // few filters: the popover is shorter than a choice list
		await page.locator('body[data-hydrated="true"]').waitFor();
		await page.locator('button:has(.fa-filter)').first().click();
		const popover = page.locator('[data-scope="popover"][data-part="content"][data-state="open"]');
		await popover.locator('div.multiselect').last().click();
		const option = popover.locator('ul.options:not(.hidden) > li').first();
		await expect(option).toBeInViewport({ ratio: 0.99 }); // clipped by the popover counts as out
		await option.click();
		await expect(popover.locator('div.multiselect').last().locator('ul.selected > li')).toHaveCount(
			1
		);
	});

	test('the row menu opens from its button', async ({ page }) => {
		await openList(page);
		await page.getByTestId('tablerow-menu-button').first().click();
		await expect(page.getByRole('menu')).toBeVisible();
		await expect(page.getByRole('menu')).toBeInViewport({ ratio: 0.99 });
	});
});
