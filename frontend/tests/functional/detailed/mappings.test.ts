import { m } from '#paraglide/messages.js';
import { FormContent, FormFieldType } from '../../utils/form-content.js';
import { LoginPage } from '../../utils/login-page.js';
import { PageContent } from '../../utils/page-content.js';
import { expect, test, TestContent } from '../../utils/test-utils.js';

const vars = TestContent.generateTestVars();
const testObjectsData: { [k: string]: any } = TestContent.itemBuilder(vars);
const FOLDER_WORKAROUND_SUFFIX = ' foo';

test('user can import required libraries and create required objects', async ({
	page,
	logedPage,
	foldersPage,
	librariesPage
}) => {
	await test.step('create required folder', async () => {
		await foldersPage.goto();
		await foldersPage.hasUrl();
		await foldersPage.createItem({
			name: vars.folderName,
			description: vars.description
		});
		// NOTE: creating one more folder not to trip up the autocomplete test utils
		await foldersPage.createItem({
			name: vars.folderName + FOLDER_WORKAROUND_SUFFIX,
			description: vars.description
		});
	});

	await test.step('import iso27001-2022 and csf-1.1', async () => {
		await librariesPage.goto();
		await librariesPage.hasUrl();
		await librariesPage.importLibrary(
			'International standard ISO/IEC 27001:2022',
			'urn:intuitem:risk:framework:iso27001-2022'
		);
		await librariesPage.goto();
		await librariesPage.hasUrl();
		await librariesPage.importLibrary('NIST CSF v1.1', 'urn:intuitem:risk:library:nist-csf-1.1');
	});
});

test('user can map iso27001-2022 audit to a new csf-1.1 audit', async ({
	page,
	logedPage,
	complianceAssessmentsPage
}) => {
	const OrgContextScore = {
		value: 75 / 5 + 1
	};

	const applyMappingButton = page.getByTestId('apply-mapping-button');

	//NOTE: The form fields can't be passed to the PageContent constructor because the form is not an usual one
	const applyMappingForm = new FormContent(page, 'Create audit from baseline', [
		{ name: 'name', type: FormFieldType.TEXT },
		{ name: 'description', type: FormFieldType.TEXT },
		{ name: 'folder', type: FormFieldType.SELECT_AUTOCOMPLETE },
		{ name: 'framework', type: FormFieldType.SELECT_AUTOCOMPLETE }
	]);

	await test.step('create and score iso27001-2022 audit', async () => {
		await complianceAssessmentsPage.goto();
		await complianceAssessmentsPage.hasUrl();
		await complianceAssessmentsPage.createItem({
			name: vars.assessmentName,
			description: vars.description,
			folder: vars.folderName,
			framework: 'International standard ISO/IEC 27001:2022'
		});

		// Enable scoring on the compliance assessment
		await page.getByTestId('edit-button').click();
		await page.getByText('More').click();
		for (const spinner of await page.locator('.loading-spinner').all()) {
			await expect(spinner).not.toBeVisible({
				timeout: 10_000
			});
		}
		await page.getByTestId('visibility-score-auditor-edit').click();
		// New audits take the organisation scale (0-5); this test scores on 0-100.
		await page.getByTestId('score-scale-0-100').click();
		await page.getByTestId('save-button').click();

		await page.waitForTimeout(5000);

		const OrgContextTree = await complianceAssessmentsPage.itemDetail.treeViewItem(
			'4.1 - Understanding the organization and its context',
			['core - Clauses', '4 - Context of the organization']
		);
		await OrgContextTree.content.click();

		await page.waitForURL('/requirement-assessments/**');
		await expect(page.getByTestId('progress-ring-svg')).toHaveAttribute('data-value', '0');

		await page.getByTestId('form-input-result').selectOption('compliant');

		const slider = page.getByTestId('range-slider-input');
		await expect(slider).toBeVisible();
		await slider.focus();
		for (let i = 1; i < OrgContextScore.value; i++) {
			await slider.press('ArrowRight');
		}
		await expect(page.getByTestId('progress-ring-svg')).toHaveAttribute('data-value', '75');

		await page.getByTestId('save-no-continue-button').click();
		await complianceAssessmentsPage.isToastVisible('successfully saved', 'i');
		await page.goBack();
		await page.waitForURL(complianceAssessmentsPage.url + '/**');
		await expect(OrgContextTree.progressRadial).toHaveAttribute(
			'data-value',
			OrgContextScore.progress
		);
	});

	await test.step('apply mapping to new csf 1.1 audit', async () => {
		//NOTE: imitates PageContent.createItem(), since our form is not a "classic"" one
		// This could be improved
		await applyMappingButton.click();
		// "Apply mapping" now opens a direction chooser; pick "Map to a framework"
		// (create a new audit) to reach the create form.
		await page.getByTestId('map-to-framework-card').click();
		await applyMappingForm.hasTitle();
		if (page) {
			await page.waitForLoadState('networkidle');
		}
		// Hold the framework's settings back: saving before they load would send the source audit's scale.
		const frameworkSettings = /\/frameworks\/[0-9a-f-]{36}$/;
		let releaseSettings = () => {};
		const settingsHeld = new Promise<void>((resolve) => (releaseSettings = resolve));
		await page.route(frameworkSettings, async (route) => {
			await settingsHeld;
			await route.continue();
		});
		await applyMappingForm.fill({
			name: 'Mapped-' + vars.assessmentName,
			description: vars.description,
			folder: vars.folderName,
			framework: vars.framework.name
		});
		// Enable scoring on the new CA via the visibility editor in the modal.
		// (The More dropdown is auto-expanded by form.fill() above.)
		await page.getByTestId('visibility-score-auditor-edit').click();
		await expect(applyMappingForm.saveButton).toBeDisabled();
		releaseSettings();
		await applyMappingForm.saveButton.click();
		await expect(applyMappingForm.formTitle).not.toBeVisible();
		await complianceAssessmentsPage.isToastVisible(
			'The audit object has been successfully created',
			'i'
		);
	});
	await test.step('verify that mapping worked correctly', async () => {
		const IDGV4TreeViewItem = await complianceAssessmentsPage.itemDetail.treeViewItem('ID.GV-4', [
			'ID - Identify',
			'ID.GV - Governance'
		]);
		await IDGV4TreeViewItem.content.click();

		await page.waitForURL('/requirement-assessments/**');
		for (const spinner of await page.locator('.loading-spinner').all()) {
			await expect(spinner).not.toBeVisible({
				timeout: 10_000
			});
		}

		// ISO 27001 4.1 reaches ID.GV-4 through Adobe CCF RM-02; both links are partial.
		await expect(page.getByTestId('form-input-result')).toHaveValue('partially_compliant');
		// The new audit is on CSF's 1-4 scale, not the source audit's.
		await expect(page.getByTestId('score-field').getByTestId('progress-ring-svg')).toHaveAttribute(
			'data-max',
			'4'
		);
		await page.getByRole('button', { name: m.showInferences() }).click();
		await expect(
			page.getByRole('link', { name: 'Understanding the organization and its context' })
		).toBeVisible();

		await page.getByTestId('save-no-continue-button').click();
		await complianceAssessmentsPage.isToastVisible('successfully saved', 'i');
		await page.goBack();
		await page.waitForURL(complianceAssessmentsPage.url + '/**');
	});

	// Map-from = inbound direction (pull a source audit's results INTO the
	// current one). We create a fresh, empty target audit and pull the
	// previously-mapped audit into it twice: the first pull applies the data
	// (changes exist -> confirm), the second is a no-op (idempotent -> the
	// no-changes notice shows and confirmation is disabled).
	const pullTargetName = 'PullTarget-' + vars.assessmentName;

	// Helper: open the empty target audit, run "Apply mapping -> Map from an
	// audit" sourcing the mapped audit, and land on the preview page. The
	// target is excluded from the picker, and the mapped audit's name is unique,
	// so the source selection is unambiguous.
	async function openMapFromPreview() {
		await complianceAssessmentsPage.goto();
		await complianceAssessmentsPage.hasUrl();
		await complianceAssessmentsPage.viewItemDetail(pullTargetName);
		await applyMappingButton.click();
		await page.getByTestId('map-from-audit-card').click();
		const mapFromForm = new FormContent(page, m.mapFromAudit(), [
			{ name: 'source_audit', type: FormFieldType.SELECT_AUTOCOMPLETE }
		]);
		await mapFromForm.hasTitle();
		await mapFromForm.fill({ source_audit: 'Mapped-' + vars.assessmentName });
		await page.getByTestId('map-from-submit-button').click();
		await page.waitForURL(/map-from-preview/);
	}

	await test.step('create an empty target audit for map-from', async () => {
		await complianceAssessmentsPage.goto();
		await complianceAssessmentsPage.hasUrl();
		await complianceAssessmentsPage.createItem({
			name: pullTargetName,
			description: vars.description,
			folder: vars.folderName,
			framework: vars.framework.name
		});

		// Enable scoring so the target accepts scored data from the source.
		await page.getByTestId('edit-button').click();
		await page.getByText('More').click();
		for (const spinner of await page.locator('.loading-spinner').all()) {
			await expect(spinner).not.toBeVisible({
				timeout: 10_000
			});
		}
		await page.getByTestId('visibility-score-auditor-edit').click();
		// New audits take the organisation scale (0-5); this test scores on 0-100.
		await page.getByTestId('score-scale-0-100').click();
		await page.getByTestId('save-button').click();
		await page.waitForTimeout(5000);
	});

	await test.step('map from into the empty target: changes are applied', async () => {
		await openMapFromPreview();
		// The target is empty, so the mapping produces changes and confirm is enabled.
		await expect(page.getByTestId('confirm-mapping-button')).toBeEnabled();
		await page.getByTestId('confirm-mapping-button').click();
		await page.waitForURL(/\/compliance-assessments\/[0-9a-f-]{36}/i);
		await complianceAssessmentsPage.isToastVisible('updated successfully', 'i');
	});

	await test.step('map from again: no change (idempotent)', async () => {
		await openMapFromPreview();
		// The target now mirrors the source, so nothing would change: the
		// no-changes notice shows and confirmation is disabled.
		await expect(page.getByTestId('map-from-no-changes')).toBeVisible();
		await expect(page.getByTestId('confirm-mapping-button')).toBeDisabled();
	});
});

async function deleteFolder(foldersPage: PageContent, folderName: string) {
	await foldersPage.deleteItemButton(folderName).click();
	await expect(foldersPage.deletePromptConfirmTextField()).toBeVisible();
	await foldersPage.deletePromptConfirmTextField().fill(m.yes());
	await foldersPage.deletePromptConfirmButton().click();
}

test.afterAll('cleanup', async ({ browser }) => {
	const page = await browser.newPage();
	const loginPage = new LoginPage(page);
	const foldersPage = new PageContent(page, '/folders', 'Domains');

	await loginPage.goto();
	await loginPage.login();
	await foldersPage.goto();

	await deleteFolder(foldersPage, vars.folderName);
	await deleteFolder(foldersPage, vars.folderName + FOLDER_WORKAROUND_SUFFIX);

	await expect(foldersPage.getRow(vars.folderName)).not.toBeVisible();
	await page.close();
});
