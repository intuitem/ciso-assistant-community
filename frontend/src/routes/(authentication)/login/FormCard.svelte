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
	import { shouldRedirectToSSO } from './auto-sso';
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
	let submitting = $state(false);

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
			title: m.mfaAuthenticateTitle(),
			body: m.enterCodeGeneratedByApp()
		};
		modalStore.trigger(modal);
	}

	run(() => {
		form && form.mfaFlow ? modalMFAAuthenticate() : null;
	});

	// Reset submitting state when form action returns
	run(() => {
		if (form !== undefined) submitting = false;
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

	const autoSSO = $derived(shouldRedirectToSSO(page.url, data.SSOInfo));

	onMount(() => {
		if (autoSSO) triggerSSO();
	});
</script>

<div class="p-8 sm:p-10 rounded-xl shadow-lg bg-surface-50-950 border border-surface-200-800">
	<div data-testid="login" class="flex flex-col w-full space-y-6">
		{#if autoSSO}
			<div class="flex flex-col items-center space-y-4 py-8">
				<div class="text-primary-500 text-3xl">
					<i class="fa-solid fa-circle-notch fa-spin" aria-hidden="true"></i>
				</div>
				<p class="text-center text-surface-600-400 text-sm">{m.loginSSO()}…</p>
			</div>
		{:else}
			<div class="space-y-1">
				<h1 class="text-2xl font-bold text-surface-950-50">
					{m.signIn()}
				</h1>
				<p class="text-surface-600-400 text-sm">
					{page.url.searchParams.get('next')?.startsWith('/auditee-assessments/')
						? m.loginToOpenQuestionnaire()
						: m.accessYourWorkspace()}
				</p>
			</div>

			<div class="w-full">
				<SuperForm
					class="flex flex-col space-y-4"
					data={data?.form}
					dataType="form"
					validators={zod(loginSchema)}
					action="?/login&next={encodeURIComponent(page.url.searchParams.get('next') || '/')}"
					onSubmit={() => (submitting = true)}
				>
					{#snippet children({ form })}
						<TextField type="email" {form} field="username" label={m.email()} />
						<TextField type="password" {form} field="password" label={m.password()} />
						<div class="flex flex-row justify-end">
							<a
								href="/password-reset"
								class="text-sm text-primary-800-200 hover:text-primary-600-400 transition-colors"
								data-testid="forgot-password-btn"
							>
								{m.forgtPassword()}?
							</a>
						</div>
						<button
							class="btn preset-filled-primary-500 font-semibold w-full h-11"
							data-testid="login-btn"
							type="submit"
							disabled={submitting}
						>
							{#if submitting}
								<i class="fa-solid fa-circle-notch fa-spin mr-2" aria-hidden="true"></i>
							{/if}
							{m.login()}
						</button>
					{/snippet}
				</SuperForm>
			</div>

			{#if data.SSOInfo.is_enabled}
				<div class="flex items-center space-x-3">
					<hr class="flex-1 border-surface-200-800" />
					<span class="text-surface-500 text-xs uppercase tracking-wider">{m.or()}</span>
					<hr class="flex-1 border-surface-200-800" />
				</div>
				<button class="btn preset-tonal-primary font-semibold w-full h-11" onclick={triggerSSO}>
					<i class="fa-solid fa-key mr-2" aria-hidden="true"></i>{m.loginSSO()}
				</button>
			{/if}
		{/if}
	</div>
</div>
