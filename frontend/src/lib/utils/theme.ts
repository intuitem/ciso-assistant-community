import { writable } from 'svelte/store';
import { browser } from '$app/env';
import { getCookie, setCookie, deleteCookie } from '#lib/utils/cookies.js';

export const THEMES = ['light', 'dark', 'system'] as const;
export type ThemeMode = (typeof THEMES)[number];

const STORAGE_KEY = 'ciso-theme';

// Store the theme selected on public pages in a temporary cookie.
// Once the user is authenticated, sync the theme with the backend
// and remove the cookie after a successful update.
const PENDING_THEME_COOKIE = 'ciso-theme-pending';

function getStoredTheme(): ThemeMode {
	if (!browser) return 'light';
	return (localStorage.getItem(STORAGE_KEY) as ThemeMode) || 'system';
}

function getSystemPreference(): 'light' | 'dark' {
	if (!browser) return 'light';
	return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

function resolveTheme(mode: ThemeMode): 'light' | 'dark' {
	return mode === 'system' ? getSystemPreference() : mode;
}

function applyTheme(resolved: 'light' | 'dark') {
	if (!browser) return;
	const html = document.documentElement;
	if (resolved === 'dark') {
		html.classList.add('dark');
	} else {
		html.classList.remove('dark');
	}
}

export const themeMode = writable<ThemeMode>(getStoredTheme());
export const resolvedTheme = writable<'light' | 'dark'>(resolveTheme(getStoredTheme()));

themeMode.subscribe((mode) => {
	if (!browser) return;
	localStorage.setItem(STORAGE_KEY, mode);
	const resolved = resolveTheme(mode);
	resolvedTheme.set(resolved);
	applyTheme(resolved);
});

if (browser) {
	window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => {
		let currentMode: ThemeMode = 'system';
		themeMode.subscribe((m) => (currentMode = m))();
		if (currentMode === 'system') {
			const resolved = getSystemPreference();
			resolvedTheme.set(resolved);
			applyTheme(resolved);
		}
	});
}

export async function setTheme(mode: ThemeMode, syncToBackend = true) {
	if (!browser) return;

	themeMode.set(mode);

	// Save pending theme if the user is changing the theme on a page not needing to be logged in
	if (!syncToBackend) {
        setCookie(PENDING_THEME_COOKIE, mode);
        return;
    }

	
	try {
		const response = await fetch('/fe-api/user-preferences', {
			method: 'PATCH',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ ui: { theme: mode } })
		});

		if (!response.ok || response.redirected) {
			throw new Error('Failed to save theme preference');
		}

		deleteCookie(PENDING_THEME_COOKIE);
	} catch (e) {
		console.warn('Failed to sync theme preference to server:', e);
	}
	
}

function isValidThemeMode(value: unknown): value is ThemeMode {
    return THEMES.some((theme) => theme === value);
}

export function initThemeFromUser(preferences: { ui?: { theme?: ThemeMode } } | undefined) {
	if (!browser) return;

	const pendingTheme = getCookie(PENDING_THEME_COOKIE)

	if(isValidThemeMode(pendingTheme)) {
		setTheme(pendingTheme)
		return;
	}

	const serverTheme = preferences?.ui?.theme;
	themeMode.set(serverTheme ?? getStoredTheme());
}
