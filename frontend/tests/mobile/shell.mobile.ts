import { expect, test, type Page } from '@playwright/test';

async function open(page: Page, path = '/my-profile') {
	await page.goto(path);
	await expect(page).toHaveURL(new RegExp(`${path}$`)); // not redirected to /login
	await page.locator('body[data-hydrated="true"]').waitFor();
}

test('a dialog takes the width of the screen below lg only, and does not scroll sideways', async ({
	page
}) => {
	const { width } = page.viewportSize()!;
	await open(page, '/applied-controls');
	await page.getByTestId('add-button').first().click();
	const dialog = page.getByTestId('modal-component').locator('> *');
	await expect(dialog.getByTestId('save-button')).toBeInViewport({ ratio: 1 });
	const dialogWidth = expect.poll(async () => (await dialog.boundingBox())?.width);
	await (width < 1024 ? dialogWidth.toBe(width) : dialogWidth.toBeLessThan(width));
	expect(await dialog.evaluate((el) => el.scrollWidth - el.clientWidth)).toBe(0);
});

test.describe('drawer', () => {
	// The sidebar is a drawer below md only
	test.skip(({ viewport }) => (viewport?.width ?? 0) >= 768, 'below md only');

	test('the drawer has its own close button and gives focus back', async ({ page }) => {
		await open(page);
		const hamburger = page.locator('#sidebar-menu-btn');
		const close = page.getByTestId('sidebar-close-btn');
		await expect(close).not.toBeInViewport();
		await hamburger.click();
		await expect(close).toBeInViewport();
		await expect(close).toBeFocused();
		await expect(page.locator('body')).toHaveCSS('overflow', 'hidden');
		await close.click();
		await expect(close).not.toBeInViewport();
		await expect(hamburger).toBeFocused();
	});

	test('the menu button tells whether the drawer is open', async ({ page }) => {
		test.skip(
			!!process.env.MOBILE_ENTERPRISE,
			'the Enterprise header has a menu button of its own'
		);
		await open(page);
		const hamburger = page.locator('#sidebar-menu-btn');
		await expect(hamburger).toHaveAttribute('aria-expanded', 'false');
		await hamburger.click();
		await expect(hamburger).toHaveAttribute('aria-expanded', 'true');
	});

	test('the page behind the open drawer is out of reach', async ({ page }) => {
		await open(page);
		await page.locator('#sidebar-menu-btn').click();
		await expect(page.locator('main')).toHaveAttribute('inert');
		await page.keyboard.press('Escape');
		await expect(page.locator('main')).not.toHaveAttribute('inert');
		await expect(page.locator('#sidebar-menu-btn')).toBeFocused();
	});

	test('the More menu of the drawer stays on the screen', async ({ page }) => {
		await open(page);
		await page.locator('#sidebar-menu-btn').click();
		await page.getByTestId('sidebar-more-btn').click();
		await expect(page.getByTestId('sidebar-more-panel')).toBeInViewport({ ratio: 0.99 });
	});

	test('the guided tour closes the drawer for steps on the page', async ({ page }) => {
		await open(page, '/folders');
		// The header has no room for this button: it is in the More menu of the drawer
		await page.locator('#sidebar-menu-btn').click();
		await page.getByTestId('sidebar-more-btn').click();
		await page.getByTestId('get-started-button').click();
		await page.getByRole('button', { name: /guided tour/i }).click();
		const next = page.locator('.driver-popover-next-btn');
		await expect(next).toBeVisible();

		let pageSteps = 0;
		for (let step = 0; step < 30; step++) {
			const target = await page.evaluate(() => {
				const element = document.querySelector('.driver-active-element');
				if (!element || element.id === 'driver-dummy-element') return 'none';
				return element.closest('#app-sidebar') ? 'drawer' : 'page';
			});
			if (target !== 'none') {
				// The drawer itself is inert while it is closed
				const drawer = expect(page.locator('#app-sidebar'));
				await (target === 'drawer' ? drawer.not : drawer).toHaveAttribute('inert');
			}
			if (target === 'page') {
				pageSteps++;
				expect(
					await page.evaluate(
						() => !!document.querySelector('.driver-active-element')?.closest('[inert]')
					)
				).toBe(false);
			}
			await next.click();
			await page.waitForTimeout(700); // driver.js animation
			if (!(await page.locator('body.driver-active').count())) break;
		}
		expect(pageSteps).toBeGreaterThan(0);
		await expect(page.locator('.driver-popover')).toHaveCount(0);
		await expect(page.locator('#app-sidebar')).toHaveAttribute('inert');
	});
});
