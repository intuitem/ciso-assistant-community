<script lang="ts">
	import { run } from 'svelte/legacy';
	import { onMount } from 'svelte';

	import SuperForm from '#lib/components/Forms/Form.svelte';
	import TextField from '#lib/components/Forms/TextField.svelte';
	import { loginSchema } from '#lib/utils/schemas.js';

	import { page } from '$app/state';
	import { redirectToProvider } from '#lib/allauth.js';
	import { getSecureRedirect } from '#lib/utils/helpers.js';
	import { zod4 as zod } from 'sveltekit-superforms/adapters';
	import MfaAuthenticateModal from './mfa/components/MFAAuthenticateModal.svelte';
	import { m } from '#paraglide/messages.js';
	import {
		getModalStore,
		type ModalComponent,
		type ModalSettings,
		type ModalStore
	} from '#lib/components/Modals/stores.js';

	interface Props {
		data: any;
		form: any;
	}

	let { data, form }: Props = $props();

	const modalStore: ModalStore = getModalStore();

	function modalMFAAuthenticate(): void {
		const mfaTypes: string[] = form?.mfaFlow?.types ?? ['totp'];
		const modalComponent: ModalComponent = {
			ref: MfaAuthenticateModal,
			props: {
				_form: data.mfaAuthenticateForm,
				formAction: '?/mfaAuthenticate',
				mfaTypes
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			// Data
			title: m.mfaAuthenticateTitle(),
			body: m.enterCodeGeneratedByApp()
		};
		modalStore.trigger(modal);
	}

	run(() => {
		form && form.mfaFlow ? modalMFAAuthenticate() : null;
	});

	function getSSOCallbackURL(callbackURL: string): string {
		const url = new URL(callbackURL);
		const next = getSecureRedirect(page.url.searchParams.get('next')) || '/';

		url.pathname = '/sso/authenticate';
		url.search = '';
		url.searchParams.set('next', next);
		return url.toString();
	}

	function triggerSSO(): void {
		redirectToProvider(
			data.SSOInfo.sp_entity_id,
			getSSOCallbackURL(data.SSOInfo.callback_url),
			'login'
		);
	}

	// `/login?sso` (optionally with `&next=`) skips the form and goes straight to
	// the identity provider. Excluded users (keep_local_login) can still reach the
	// form via plain `/login`.
	const autoSSO = $derived(data.SSOInfo?.is_enabled && page.url.searchParams.has('sso'));

	onMount(() => {
		if (autoSSO) triggerSSO();
	});
</script>

<div
	class="flex flex-col w-7/8 lg:w-3/4 p-10 rounded-lg shadow-lg bg-surface-50-950 bg-opacity-[.90]"
>
	<div data-testid="login" class="flex flex-col w-full items-center space-y-4">
		{#if autoSSO}
			<div class="bg-primary-300 px-6 py-5 rounded-full text-3xl">
				<i class="fa-solid fa-circle-notch fa-spin"></i>
			</div>
			<p class="text-center text-surface-600-400 text-sm">{m.loginSSO()}…</p>
		{:else}
			<div class="bg-primary-300 px-6 py-5 rounded-full text-3xl">
				<i class="fa-solid fa-right-to-bracket"></i>
			</div>
			<h3
				class="font-bold leading-tight tracking-tight md:text-2xl bg-linear-to-r from-pink-500 to-violet-600 bg-clip-text text-transparent"
			>
				{m.logIntoYourAccount()}
			</h3>
			<p class="text-center text-surface-600-400 text-sm">
				{page.url.searchParams.get('next')?.startsWith('/auditee-assessments/')
					? m.loginToOpenQuestionnaire()
					: m.youNeedToLogIn()}
			</p>
			<div class="w-full">
				<!-- SuperForm with dataType 'form' -->
				<SuperForm
					class="flex flex-col space-y-3"
					data={data?.form}
					dataType="form"
					validators={zod(loginSchema)}
					action="?/login&next={encodeURIComponent(page.url.searchParams.get('next') || '/')}"
				>
					{#snippet children({ form })}
						<TextField type="email" {form} field="username" label={m.email()} />
						<TextField type="password" {form} field="password" label={m.password()} />
						<div class="flex flex-row justify-end">
							<a
								href="/password-reset"
								class="flex items-center space-x-2 text-primary-800-200 hover:text-primary-600-400"
								data-testid="forgot-password-btn"
							>
								<p class="">{m.forgtPassword()}?</p>
							</a>
						</div>
						<p class="">
							<button
								class="btn preset-filled-primary-500 font-semibold w-full"
								data-testid="login-btn"
								type="submit">{m.login()}</button
							>
						</p>
					{/snippet}
				</SuperForm>
			</div>
			{#if data.SSOInfo.is_enabled}
				<div class="flex items-center justify-center w-full space-x-2">
					<hr class="w-64 items-center bg-surface-200-800 border-0" />
					<span class="flex items-center text-surface-600-400 text-sm">{m.or()}</span>
					<hr class="w-64 items-center bg-surface-200-800 border-0" />
				</div>
				<button class="btn preset-tonal-primary font-semibold w-full" onclick={triggerSSO}>
					<i class="fa-solid fa-key mr-2"></i>{m.loginSSO()}
				</button>
			{/if}
		{/if}
	</div>
</div>
