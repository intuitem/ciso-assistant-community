import { expect, test as setup } from '@playwright/test';
import { mkdirSync, rmSync } from 'node:fs';

const SHOTS = process.env.MOBILE_SHOTS_DIR ?? 'tests/mobile/screenshots';

const STATE = process.env.MOBILE_STATE ?? 'tests/mobile/.auth/state.json';

setup('authenticate', async ({ page }) => {
	const email = process.env.MOBILE_EMAIL;
	const password = process.env.MOBILE_PASSWORD;
	if (!email || !password) throw new Error('MOBILE_EMAIL and MOBILE_PASSWORD are required');

	// fresh run: wipe previous screenshots (MOBILE_KEEP=1 to keep, e.g. when re-running a subset)
	if (!process.env.MOBILE_KEEP) rmSync(SHOTS, { recursive: true, force: true });
	mkdirSync(SHOTS, { recursive: true });

	await page.goto('/login');
	await page.locator('body[data-hydrated="true"]').waitFor();
	await page.getByTestId('form-input-username').fill(email);
	await page.getByTestId('form-input-password').fill(password);
	await page.getByTestId('login-btn').click();

	await expect(page).not.toHaveURL(/\/login/, { timeout: 60000 }); // dev server compiles /analytics on first hit
	await page.context().storageState({ path: STATE });
});
