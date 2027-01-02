import { expect, test } from '../utils/test-utils.js';

test('a dialog closes when the user leaves its page', async ({ logedPage, sideBar, page }) => {
	const origin = page.url();
	await sideBar.click('organization', '/perimeters');
	await page.getByTestId('add-button').click();
	await expect(logedPage.modalTitle).toBeVisible();

	await page.goBack();
	await expect(page).toHaveURL(origin);
	await expect(logedPage.modalTitle).toBeHidden();
});
