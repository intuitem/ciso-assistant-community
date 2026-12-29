import { defineConfig, devices } from '@playwright/test';

// Signed-in session, written by the setup project. One file per backend.
const storageState = process.env.MOBILE_STATE ?? 'tests/mobile/.auth/state.json';
const baseURL = process.env.MOBILE_BASE_URL ?? 'https://localhost:8443';

export default defineConfig({
	// No webServer: point MOBILE_BASE_URL at a running stack (docker compose / Caddy).
	testDir: 'tests/mobile',
	outputDir: 'tests/mobile/results',
	fullyParallel: true,
	retries: 0,
	workers: 2,
	timeout: 90 * 1000,
	reporter: [['list']],
	use: {
		baseURL,
		ignoreHTTPSErrors: true,
		screenshot: 'off',
		video: 'off',
		trace: 'off'
	},
	projects: [
		{
			name: 'setup',
			testMatch: /auth\.setup\.ts/,
			use: { ...devices['Desktop Chrome'] }
		},
		{
			name: 'iphone-15',
			testMatch: /.*\.mobile\.ts/,
			dependencies: ['setup'],
			use: { ...devices['iPhone 15'], storageState }
		},
		{
			name: 'pixel-7',
			testMatch: /.*\.mobile\.ts/,
			dependencies: ['setup'],
			use: { ...devices['Pixel 7'], storageState }
		},
		{
			// 768px: the narrowest window with the desktop layout
			name: 'ipad-mini',
			testMatch: /.*\.mobile\.ts/,
			dependencies: ['setup'],
			use: { ...devices['iPad Mini'], storageState }
		},
		{
			// the desktop layout, for comparing before and after a change
			name: 'desktop-1280',
			testMatch: /.*\.mobile\.ts/,
			dependencies: ['setup'],
			use: {
				...devices['Desktop Chrome'],
				viewport: { width: 1280, height: 800 },
				storageState
			}
		}
	]
});
