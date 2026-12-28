import { ALLAUTH_API_URL, BASE_API_URL } from '#lib/utils/constants.js';
import { error, fail, isRedirect } from '@sveltejs/kit';
import type { Actions, PageServerLoad } from './$types';
import { activateTOTPSchema, registerWebAuthnSchema } from '#lib/utils/schemas.js';
import { message, setError, superValidate } from 'sveltekit-superforms';
import { zod4 as zod } from 'sveltekit-superforms/adapters';
import { setFlash } from 'sveltekit-flash-message/server';
import { m } from '#paraglide/messages.js';
import { safeTranslate } from '#lib/utils/i18n.js';
import { z } from 'zod';
import { AuthTokenCreateSchema } from '#lib/utils/schemas.js';

export const load: PageServerLoad = async (event) => {
	const authenticatorsEndpoint = `${ALLAUTH_API_URL}/account/authenticators`;
	const authenticatorsResponse = await event
		.fetch(authenticatorsEndpoint)
		.then((res) => res.json());
	if (authenticatorsResponse.status !== 200) {
		console.error('Could not get authenticators', authenticatorsResponse);
		throw error(authenticatorsResponse.status, 'Could not get authenticators');
	}
	const authenticators = authenticatorsResponse.data;

	let totp = null;
	let recoveryCodes = null;

	const totpEndpoint = `${authenticatorsEndpoint}/totp`;
	const totpResponse = await event.fetch(totpEndpoint).then((res) => res.json());
	totp = totpResponse.meta;

	if (
		Array.isArray(authenticators) &&
		authenticators.find((auth) => auth.type === 'recovery_codes')
	) {
		const recoveryCodesEndpoint = `${authenticatorsEndpoint}/recovery-codes`;
		const recoveryCodesResponse = await event
			.fetch(recoveryCodesEndpoint)
			.then((res) => res.json());
		if (recoveryCodesResponse.status === 200) {
			recoveryCodes = recoveryCodesResponse.data;
		}
	}

	const webauthnCredentials = Array.isArray(authenticators)
		? authenticators.filter((auth: { type: string }) => auth.type === 'webauthn')
		: [];

	let webauthnCreationOptions = null;
	try {
		const webauthnEndpoint = `${ALLAUTH_API_URL}/account/authenticators/webauthn`;
		const webauthnRes = await event.fetch(webauthnEndpoint);
		if (webauthnRes.ok) {
			const webauthnData = await webauthnRes.json();
			webauthnCreationOptions = webauthnData.data?.creation_options ?? null;
		}
	} catch (err) {
		if (isRedirect(err)) throw err;
		console.error('Could not fetch WebAuthn creation options');
	}

	const activateTOTPForm = await superValidate(zod(activateTOTPSchema));
	const registerWebAuthnForm = await superValidate(zod(registerWebAuthnSchema));
	const personalAccessTokenCreateForm = await superValidate(zod(AuthTokenCreateSchema));
	const personalAccessTokenDeleteForm = await superValidate(zod(z.object({ id: z.string() })));
	const patUser = await event.locals.getUser();
	const isFirstParty = patUser != null && !patUser.is_third_party;
	const patAllowed = isFirstParty && patUser.can_use_pat !== false;
	// Turned off by an administrator: said on the page, unlike for third parties,
	// who never had the section.
	const patBlocked = isFirstParty && !patAllowed;
	let personalAccessTokens = [];

	if (patAllowed) {
		const personalAccessTokensEndpoint = `${BASE_API_URL}/iam/auth-tokens/`;
		const personalAccessTokensResponse = await event.fetch(personalAccessTokensEndpoint);
		if (!personalAccessTokensResponse.ok) {
			console.error('Could not get personal access tokens', personalAccessTokensResponse);
			throw error(personalAccessTokensResponse.status, 'Could not get personal access tokens');
		}
		personalAccessTokens = await personalAccessTokensResponse.json();
	}

	// null on failure, so the page can tell an error from "no apps"
	const connectedApps = await event
		.fetch(`${BASE_API_URL}/iam/connected-apps/`)
		.then((res) => (res.ok ? res.json() : null))
		.catch(() => null);

	// Third parties get the same narrow nav whatever the flags say, so there is
	// nothing for them to personalise.
	// Null on failure rather than throwing: the modules section just doesn't
	// render, instead of taking the whole settings page down.
	const moduleVisibility = isFirstParty
		? await event
				.fetch(`${BASE_API_URL}/settings/feature-flags/effective/`)
				.then((res) => (res.ok ? res.json() : null))
				.catch(() => null)
		: null;

	return {
		authenticators,
		totp,
		moduleVisibility,
		activateTOTPForm,
		recoveryCodes,
		webauthnCredentials,
		webauthnCreationOptions,
		registerWebAuthnForm,
		patAllowed,
		patBlocked,
		personalAccessTokens,
		personalAccessTokenCreateForm,
		personalAccessTokenDeleteForm,
		connectedApps,
		title: m.settings()
	};
};

export const actions: Actions = {
	activateTOTP: async (event) => {
		const formData = await event.request.formData();
		if (!formData) return fail(400, { error: 'No form data' });

		const form = await superValidate(formData, zod(activateTOTPSchema));
		if (!form.valid) return fail(400, { form });

		const endpoint = `${ALLAUTH_API_URL}/account/authenticators/totp`;
		const requestInitOptions: RequestInit = {
			method: 'POST',
			body: JSON.stringify(form.data)
		};

		const response = await event.fetch(endpoint, requestInitOptions);
		const data = await response.json();

		if (data.status !== 200) {
			console.error('Could not activate TOTP', data);
			if (Object.hasOwn(data, 'errors')) {
				data.errors.forEach((error) => {
					console.log('error', error.param, safeTranslate(error.code));
					setError(form, error.param, error.message);
				});
			}
			return fail(data.status, { form });
		}

		// Revoke all user sessions (except the one which activated the TOTP)
		try {
			const revokeResponse = await event.fetch(`${BASE_API_URL}/iam/revoke-sessions/`, {
				method: 'POST'
			});
			if (!revokeResponse.ok) {
				console.error('Failed to revoke other sessions', await revokeResponse.text());
			}
		} catch (error) {
			console.error('Error revoking other sessions', error);
		}

		setFlash({ type: 'success', message: m.successfullyActivatedTOTP() }, event);
		return { form };
	},
	deactivateTOTP: async (event) => {
		const formData = await event.request.formData();
		if (!formData) return fail(400, { error: 'No form data' });

		const form = await superValidate(
			formData,
			zod(
				z.object({
					any: z.any()
				})
			)
		);

		const endpoint = `${ALLAUTH_API_URL}/account/authenticators/totp`;
		const requestInitOptions: RequestInit = {
			method: 'DELETE'
		};

		const response = await event.fetch(endpoint, requestInitOptions).then((res) => res.json());
		if (response.status !== 200) {
			console.error('Could not deactivate TOTP', response);
			return fail(response.status, { error: 'Could not deactivate TOTP' });
		}

		setFlash({ type: 'success', message: m.successfullyDeactivatedTOTP() }, event);
		return { form };
	},
	regenerateRecoveryCodes: async (event) => {
		const recoveryCodesEndpoint = `${ALLAUTH_API_URL}/account/authenticators/recovery-codes`;
		const requestInitOptions: RequestInit = {
			method: 'POST'
		};

		const response = await event
			.fetch(recoveryCodesEndpoint, requestInitOptions)
			.then((res) => res.json());

		if (response.status !== 200) {
			console.error('Could not regenerate recovery codes', response);
			setFlash({ type: 'error', message: m.errorRegeneratingRecoveryCodes() }, event);
			return fail(response.status, { error: 'Could not regenerate recovery codes' });
		}

		return { recoveryCodes: response.data };
	},
	createPAT: async (event) => {
		const patUser = await event.locals.getUser();
		if (!patUser || patUser.is_third_party) {
			return fail(403, { error: 'Forbidden' });
		}

		const formData = await event.request.formData();
		if (!formData) return fail(400, { error: 'No form data' });

		const form = await superValidate(formData, zod(AuthTokenCreateSchema));
		if (!form.valid) return fail(400, { form });

		const endpoint = `${BASE_API_URL}/iam/auth-tokens/`;
		const requestInitOptions: RequestInit = {
			method: 'POST',
			body: JSON.stringify(form.data)
		};

		const response = await event.fetch(endpoint, requestInitOptions);

		if (!response.ok) {
			console.error('Could not create PAT');
			try {
				const errorResponse = await response.json();
				const errorMessage = errorResponse?.error || m.errorCreatingPersonalAccessToken();
				setFlash({ type: 'error', message: safeTranslate(errorMessage) }, event);
			} catch (e) {
				setFlash({ type: 'error', message: m.errorCreatingPersonalAccessToken() }, event);
			}
			return fail(response.status, { form });
		}

		const data = await response.json();
		return message(form, { status: response.status, data });
	},
	registerWebAuthn: async (event) => {
		const formData = await event.request.formData();
		if (!formData) return fail(400, { error: 'No form data' });

		const form = await superValidate(formData, zod(registerWebAuthnSchema));
		if (!form.valid) return fail(400, { form });

		const credentialJson = formData.get('credential');
		if (!credentialJson || typeof credentialJson !== 'string') {
			return fail(400, { error: 'Missing credential' });
		}

		let credential;
		try {
			credential = JSON.parse(credentialJson);
		} catch {
			return fail(400, { error: 'Invalid credential' });
		}

		const endpoint = `${ALLAUTH_API_URL}/account/authenticators/webauthn`;
		const requestInitOptions: RequestInit = {
			method: 'POST',
			body: JSON.stringify({ name: form.data.name, credential })
		};

		let response;
		try {
			const res = await event.fetch(endpoint, requestInitOptions);
			response = await res.json();
		} catch {
			return fail(502, { error: 'Could not register WebAuthn credential' });
		}

		if (response.status !== 200) {
			console.error('Could not register WebAuthn credential');
			if (Object.hasOwn(response, 'errors')) {
				response.errors.forEach((error: { param: string; message: string }) => {
					setError(form, error.param as any, error.message);
				});
			}
			return fail(response.status, { form });
		}

		setFlash({ type: 'success', message: m.successfullyAddedSecurityKey() }, event);
		return { form };
	},
	removeWebAuthn: async (event) => {
		const formData = await event.request.formData();
		if (!formData) return fail(400, { error: 'No form data' });

		const form = await superValidate(formData, zod(z.object({ id: z.number() })));
		if (!form.valid) return fail(400, { form });

		const endpoint = `${ALLAUTH_API_URL}/account/authenticators/webauthn`;
		const requestInitOptions: RequestInit = {
			method: 'DELETE',
			body: JSON.stringify({ authenticators: [form.data.id] })
		};

		let response;
		try {
			const res = await event.fetch(endpoint, requestInitOptions);
			response = await res.json();
		} catch {
			return fail(502, { error: 'Could not remove WebAuthn credential' });
		}

		if (response.status !== 200) {
			console.error('Could not remove WebAuthn credential');
			return fail(response.status, { error: 'Could not remove WebAuthn credential' });
		}

		setFlash({ type: 'success', message: m.successfullyRemovedSecurityKey() }, event);
		return { form };
	},
	deletePAT: async (event) => {
		const patUser = await event.locals.getUser();
		if (!patUser || patUser.is_third_party) {
			return fail(403, { error: 'Forbidden' });
		}

		const formData = await event.request.formData();
		if (!formData) return fail(400, { error: 'No form data' });

		const form = await superValidate(formData, zod(z.object({ id: z.string() })));
		if (!form.valid) return fail(400, { form });

		const endpoint = `${BASE_API_URL}/iam/auth-tokens/${form.data.id}/`;
		const requestInitOptions: RequestInit = {
			method: 'DELETE'
		};

		const response = await event.fetch(endpoint, requestInitOptions);

		if (!response.ok) {
			console.error('Could not delete PAT');
			return fail(response.status, { form });
		}

		setFlash({ type: 'success', message: m.successfullyDeletedPersonalAccessToken() }, event);
		return message(form, { status: response.status });
	},
	revokeConnectedApp: async (event) => {
		const formData = await event.request.formData();
		if (!formData) return fail(400, { error: 'No form data' });

		const form = await superValidate(formData, zod(z.object({ id: z.string() })));
		if (!form.valid) return fail(400, { form });

		const endpoint = `${BASE_API_URL}/iam/connected-apps/${encodeURIComponent(form.data.id)}/`;
		const response = await event.fetch(endpoint, { method: 'DELETE' });

		if (!response.ok) {
			console.error('Could not revoke connected app');
			return fail(response.status, { form });
		}

		setFlash({ type: 'success', message: m.connectedAppRevoked() }, event);
		return message(form, { status: response.status });
	}
};
