import { expect, test } from '../utils/test-utils.js';
import { BACKEND_API_URL, getAuthToken } from '../utils/api.js';
import { promisify } from 'node:util';
import { gunzip } from 'node:zlib';

const gunzipAsync = promisify(gunzip);

test('Database export can be restored', async ({ logedPage, page }) => {
	test.slow();
	const modalBackdrop = page.getByTestId('modal-backdrop');

	await test.step('Dismiss any blocking modals', async () => {
		if (await modalBackdrop.isVisible()) {
			await modalBackdrop.press('Escape');
			await expect(modalBackdrop).not.toBeVisible();
		}

		if (await page.locator('#driver-dummy-element').isVisible()) {
			await page.locator('.driver-popover-close-btn').first().click();
		}
	});

	// Attempt to close any remaining modals
	await page.locator('body').press('Escape');

	await test.step('Navigate to backup/restore section', async () => {
		await page.getByRole('button', { name: 'Extra' }).click();
		await page.getByTestId('accordion-item-backup-restore').click();
		await expect(page).toHaveURL('/backup-restore');
		await expect(page.getByRole('button', { name: 'Export database' })).toBeVisible();
	});

	const authHeaders = async () => ({
		Authorization: `Token ${await getAuthToken(page.context())}`
	});
	const created = await page.request.post(`${BACKEND_API_URL}/folders/`, {
		headers: await authHeaders(),
		data: { name: `Restore marker ${Date.now()}` }
	});
	expect(created.ok(), await created.text()).toBeTruthy();
	const markerUrl = `${BACKEND_API_URL}/folders/${(await created.json()).id}/`;

	await test.step('Initiate and verify database export', async () => {
		const downloadPromise = page.waitForEvent('download');
		await page.getByRole('button', { name: 'Export database' }).click();

		const download = await downloadPromise;
		const fileName = download.suggestedFilename();

		// Verify filename pattern
		await test.step('Verify download metadata', async () => {
			expect(fileName.endsWith('.bak')).toBeTruthy();
		});

		await test.step('Verify file contents', async () => {
			const stream = await download.createReadStream();
			if (!stream) {
				throw new Error('Failed to obtain download stream');
			}
			// Collect chunks from the stream into a buffer
			const chunks: Buffer[] = [];
			for await (const chunk of stream) {
				chunks.push(chunk as Buffer);
			}
			const buffer = Buffer.concat(chunks);
			expect(buffer.length).toBeGreaterThan(0);

			// Decompress the gzip content to extract the JSON file
			const decompressedBuffer = await gunzipAsync(buffer);
			const jsonString = decompressedBuffer.toString('utf-8');
			expect(jsonString.length).toBeGreaterThan(0);

			// Parse the JSON and assert that it is valid.
			let jsonData;
			try {
				jsonData = JSON.parse(jsonString);
			} catch (error) {
				throw new Error('Decompressed content is not valid JSON');
			}
			expect(jsonData).toBeDefined();
			// expect(jsonData).toHaveProperty('meta');
		});

		await test.step('Save downloaded file', async () => {
			await download.saveAs(`./${fileName}`);
		});

		// Only a successful restore brings the marker back: a failed one is rolled back without it
		await test.step('Delete the marker after the export', async () => {
			const deleted = await page.request.delete(markerUrl, { headers: await authHeaders() });
			expect(deleted.status()).toBe(204);
		});

		await test.step('Check that export file can be imported back', async () => {
			await page.locator('#file').click();
			await page.locator('#file').setInputFiles(fileName);
			await page.getByRole('button', { name: 'Upload' }).click();
			await page.getByTestId('delete-prompt-confirm-textfield').click();
			await page.getByTestId('delete-prompt-confirm-textfield').fill('yes');
			await page.getByRole('button', { name: 'Submit' }).click();

			// Sessions are not preserved after importing the backup
			await expect(page).toHaveURL('/login?next=%2Fbackup-restore', { timeout: 200_000 });
		});

		await test.step(
			'Check that the exported data is back',
			async () => {
				await logedPage.login();
				await expect(page).toHaveURL('/backup-restore');
				const restored = await page.request.get(markerUrl, { headers: await authHeaders() });
				expect(restored.status()).toBe(200);
				await page.request.delete(markerUrl, { headers: await authHeaders() });
			},
			{ timeout: 60_000 }
		);
	});
});
