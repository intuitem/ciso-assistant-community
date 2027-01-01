/**
 * Data-breach risk assessment: "Affected personal data" is filtered by the
 * processings picked in "Affected processings".
 *
 * Seeds two processings with one personal data each through the API, then drives
 * the create form: before any processing is chosen every personal data shows
 * (the picker is unfiltered by default), and once a processing is selected only
 * its personal data remains.
 */

import { randomBytes } from 'crypto';
import { LoginPage } from '../utils/login-page.js';
import { test, expect, getUniqueValue, type Page } from '../utils/test-utils.js';
import { BACKEND_API_URL, getAuthToken } from '../utils/api.js';

function authHeaders(token: string) {
	return {
		'Content-Type': 'application/json',
		Authorization: `Token ${token}`
	};
}

async function apiGet(page: Page, token: string, path: string) {
	const response = await page.request.get(`${BACKEND_API_URL}${path}`, {
		headers: authHeaders(token)
	});
	expect(
		response.ok(),
		`GET ${path} failed: ${response.status()} ${await response.text()}`
	).toBeTruthy();
	return response.json();
}

async function apiPost(page: Page, token: string, path: string, data: Record<string, any>) {
	const response = await page.request.post(`${BACKEND_API_URL}${path}`, {
		data,
		headers: authHeaders(token)
	});
	expect(
		response.ok(),
		`POST ${path} failed: ${response.status()} ${await response.text()}`
	).toBeTruthy();
	return response.json();
}

const createdFolderIds: string[] = [];

interface SeededData {
	domain: { id: string };
	payroll: { id: string };
	hiring: { id: string };
	salary: { id: string };
	resume: { id: string };
	payrollName: string;
	hiringName: string;
	salaryName: string;
	resumeName: string;
}

/**
 * Two processings (Payroll, Hiring) in a fresh domain, each with one personal
 * data (Salary under Payroll, Resume under Hiring). Names carry a per-call suffix
 * so parallel runs don't collide.
 */
async function seedBreachData(page: Page, token: string): Promise<SeededData> {
	const s = randomBytes(3).toString('hex');
	const domain = await apiPost(page, token, '/folders/', {
		name: getUniqueValue('breach-filter-domain')
	});
	createdFolderIds.push(domain.id);

	const categories = await apiGet(
		page,
		token,
		'/terminologies/?field_path=personal_data.category&is_visible=true'
	);
	const categoryId = (categories.results ?? categories)[0].id;

	const payroll = await apiPost(page, token, '/privacy/processings/', {
		name: `Payroll-${s}`,
		folder: domain.id
	});
	const hiring = await apiPost(page, token, '/privacy/processings/', {
		name: `Hiring-${s}`,
		folder: domain.id
	});
	const salary = await apiPost(page, token, '/privacy/personal-data/', {
		name: `Salary-${s}`,
		processing: payroll.id,
		category: categoryId
	});
	const resume = await apiPost(page, token, '/privacy/personal-data/', {
		name: `Resume-${s}`,
		processing: hiring.id,
		category: categoryId
	});

	return {
		domain,
		payroll,
		hiring,
		salary,
		resume,
		payrollName: `Payroll-${s}`,
		hiringName: `Hiring-${s}`,
		salaryName: `Salary-${s}`,
		resumeName: `Resume-${s}`
	};
}

test('affected personal data is filtered by the selected processings', async ({
	logedPage,
	page
}) => {
	test.slow();
	const token = await getAuthToken(page.context());
	const { payrollName, salaryName, resumeName } = await seedBreachData(page, token);

	await page.goto('/data-breaches');
	await page.locator('body[data-hydrated="true"]').waitFor();
	await page.getByTestId('add-button').click();
	await page.getByRole('button', { name: 'Risk assessment' }).click();

	const processingsField = page.getByTestId('form-input-affected-processings');
	const personalDataField = page.getByTestId('form-input-affected-personal-data');

	// No processing selected: the picker lists every personal data.
	await personalDataField.click();
	await expect(page.getByRole('option', { name: salaryName })).toBeVisible();
	await expect(page.getByRole('option', { name: resumeName })).toBeVisible();
	await page.keyboard.press('Escape');

	// With Payroll selected, only its personal data remains.
	await processingsField.click();
	await page.getByRole('option', { name: payrollName }).click();
	await page.keyboard.press('Escape');
	await personalDataField.click();
	await expect(page.getByRole('option', { name: salaryName })).toBeVisible();
	await expect(page.getByRole('option', { name: resumeName })).toHaveCount(0);
});

test('affected personal data lists the union of several selected processings', async ({
	logedPage,
	page
}) => {
	test.slow();
	const token = await getAuthToken(page.context());
	const { payrollName, hiringName, salaryName, resumeName } = await seedBreachData(page, token);

	await page.goto('/data-breaches');
	await page.locator('body[data-hydrated="true"]').waitFor();
	await page.getByTestId('add-button').click();
	await page.getByRole('button', { name: 'Risk assessment' }).click();

	const processingsField = page.getByTestId('form-input-affected-processings');
	const personalDataField = page.getByTestId('form-input-affected-personal-data');

	// Both processings picked in one dropdown session. This exercises the
	// comma-joined `processing=a,b` in-filter, which a double-encoded query string
	// would break (the picker would come back empty instead of the union).
	await processingsField.click();
	await page.getByRole('option', { name: payrollName }).click();
	await page.getByRole('option', { name: hiringName }).click();
	await page.keyboard.press('Escape');

	await personalDataField.click();
	await expect(page.getByRole('option', { name: salaryName })).toBeVisible();
	await expect(page.getByRole('option', { name: resumeName })).toBeVisible();
});

test('editing a breach keeps personal data whose processing is not selected', async ({
	logedPage,
	page
}) => {
	test.slow();
	const token = await getAuthToken(page.context());
	const { domain, payroll, salary, resume, salaryName, resumeName } = await seedBreachData(
		page,
		token
	);

	// Resume belongs to Hiring, which is deliberately left out of the breach's
	// processings: the picker must not drop it when the edit form loads.
	const breach = await apiPost(page, token, '/privacy/data-breaches/', {
		name: getUniqueValue('divergent-breach'),
		folder: domain.id,
		discovered_on: '2026-10-13T09:00:00Z',
		breach_type: 'privacy_loss',
		risk_level: 'privacy_risk',
		status: 'privacy_discovered',
		affected_processings: [payroll.id],
		affected_personal_data: [salary.id, resume.id]
	});

	await page.goto(`/data-breaches/${breach.id}/edit`);
	await page.locator('body[data-hydrated="true"]').waitFor();
	await page.getByRole('button', { name: 'Risk assessment' }).click();

	const selectedPersonalData = page
		.getByTestId('form-input-affected-personal-data')
		.getByRole('group', { name: 'selected options' });
	await expect(selectedPersonalData).toContainText(salaryName);
	await expect(selectedPersonalData).toContainText(resumeName);
});

test('changing the processings keeps an already-linked personal data outside the new filter', async ({
	logedPage,
	page
}) => {
	test.slow();
	const token = await getAuthToken(page.context());
	const { domain, payroll, salary, resume, salaryName, resumeName } = await seedBreachData(
		page,
		token
	);

	// A third processing with no personal data. Adding it engages the cascade
	// filter (processings become [Payroll, Other]) while leaving Resume's
	// processing (Hiring) out of it.
	const otherName = `Other-${randomBytes(3).toString('hex')}`;
	await apiPost(page, token, '/privacy/processings/', {
		name: otherName,
		folder: domain.id
	});

	const breach = await apiPost(page, token, '/privacy/data-breaches/', {
		name: getUniqueValue('filter-engaged-breach'),
		folder: domain.id,
		discovered_on: '2026-10-13T09:00:00Z',
		breach_type: 'privacy_loss',
		risk_level: 'privacy_risk',
		status: 'privacy_discovered',
		affected_processings: [payroll.id],
		affected_personal_data: [salary.id, resume.id]
	});

	await page.goto(`/data-breaches/${breach.id}/edit`);
	await page.locator('body[data-hydrated="true"]').waitFor();
	await page.getByRole('button', { name: 'Risk assessment' }).click();

	// Engage the filter: adding Other remounts the picker with processing=Payroll,Other,
	// which excludes Resume's Hiring from the browsable list.
	await page.getByTestId('form-input-affected-processings').click();
	await page.getByRole('option', { name: otherName }).click();
	await page.keyboard.press('Escape');

	// Resume is outside the new filter but already linked: it must stay selected,
	// not be silently dropped by the filtered re-query.
	const selectedPersonalData = page
		.getByTestId('form-input-affected-personal-data')
		.getByRole('group', { name: 'selected options' });
	await expect(selectedPersonalData).toContainText(salaryName);
	await expect(selectedPersonalData).toContainText(resumeName);

	// And the link must survive the save round-trip, not just the UI.
	const saveResponse = page.waitForResponse(
		(response) =>
			response.request().method() === 'POST' &&
			response.url().includes(`/data-breaches/${breach.id}/edit`)
	);
	await page.getByTestId('save-button').click();
	expect((await saveResponse).ok()).toBeTruthy();

	const refetched = await apiGet(page, token, `/privacy/data-breaches/${breach.id}/`);
	const linkedIds = (refetched.affected_personal_data ?? []).map((v: string | { id: string }) =>
		typeof v === 'string' ? v : v.id
	);
	expect(linkedIds).toContain(salary.id);
	expect(linkedIds).toContain(resume.id);
});

test.afterAll('cleanup', async ({ browser }) => {
	const page = await browser.newPage();
	const loginPage = new LoginPage(page);
	await loginPage.goto();
	await loginPage.login();
	const token = await getAuthToken(page.context());
	for (const id of createdFolderIds) {
		await page.request.delete(`${BACKEND_API_URL}/folders/${id}/`, {
			headers: authHeaders(token)
		});
	}
	await page.close();
});
