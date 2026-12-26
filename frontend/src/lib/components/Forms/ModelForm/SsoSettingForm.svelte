<script lang="ts">
	import { page } from '$app/state';
	import AutocompleteSelect from '#lib/components/Forms/AutocompleteSelect.svelte';
	import UserGroupSelect from '#lib/components/Forms/UserGroupSelect.svelte';
	import Checkbox from '#lib/components/Forms/Checkbox.svelte';
	import HiddenInput from '#lib/components/Forms/HiddenInput.svelte';
	import RadioGroup from '#lib/components/Forms/RadioGroup.svelte';
	import Select from '#lib/components/Forms/Select.svelte';
	import TextArea from '#lib/components/Forms/TextArea.svelte';
	import TextField from '#lib/components/Forms/TextField.svelte';
	import type { CacheLock, ModelInfo } from '#lib/utils/types.js';
	import { m } from '#paraglide/messages.js';
	import { Accordion } from '@skeletonlabs/skeleton-svelte';
	import type { SuperForm } from 'sveltekit-superforms';
	import { applyAction, deserialize } from '$app/forms';
	import Anchor from '#lib/components/Anchor/Anchor.svelte';
	import { refreshAll } from '$app/navigation';

	interface Props {
		form: SuperForm<any>;
		model: ModelInfo;
		cacheLocks?: Record<string, CacheLock>;
		formDataCache?: Record<string, any>;
		data?: any;
	}

	let { form, model, cacheLocks = {}, formDataCache = $bindable({}), data = {} }: Props = $props();

	const formStore = form.form;

	const oidcAuthMethods = [
		'client_secret_basic',
		'client_secret_post',
		'client_secret_jwt',
		'private_key_jwt',
		'none'
	];

	const oidcAuthMethodOptions = oidcAuthMethods.map((method) => ({
		label: method,
		value: method
	}));

	let openAccordionItems = $state(['saml', 'idp', 'sp']);
	let showSecretField = $state(!page.data?.ssoSettings.oidc_has_secret);
	let showPrivateKeyField = $state(!page.data?.ssoSettings.saml_has_sp_private_key);

	// Not a nested <form>: this one renders inside ModelForm's, and browsers drop nested form
	// tags from the server HTML, which breaks hydration of the whole settings page
	async function generateKeys() {
		if (!data.is_enabled || !data.authn_request_signed) return;

		// NOTE: This is a kludge to avoid backend throwing if SSOSettings have not been saved yet.
		if (!page.data?.ssoSettings?.settings?.idp?.entity_id) {
			form.submit();
			refreshAll();
		}

		const res = await fetch('?/generateSamlKeys', {
			method: 'POST',
			body: new FormData(),
			headers: { 'x-sveltekit-action': 'true' }
		});
		const result = deserialize<{ generatedKeys?: { cert?: string } }, undefined>(await res.text());
		if (result.type === 'success' && result.data?.generatedKeys?.cert) {
			$formStore.sp_x509cert = result.data.generatedKeys.cert;
		}
		await applyAction(result);
	}
</script>

<Accordion
	value={openAccordionItems}
	onValueChange={(e) => (openAccordionItems = e.value)}
	multiple
>
	<Checkbox {form} field="is_enabled" label={m.enableSSO()} helpText={m.enableSSOHelpText()} />
	<Checkbox
		{form}
		field="force_sso"
		label={m.forceSSOLogin()}
		helpText={m.forceSSOLoginHelpText()}
		disabled={!data.is_enabled}
	/>
	<span class="text-orange-500 italic text-sm"
		><i class="fa-solid fa-circle-exclamation mr-1"></i>{m.forceSSOLoginHelpText2()}</span
	>
	<Checkbox
		{form}
		field="auto_login"
		label={m.ssoAutoLogin()}
		helpText={m.ssoAutoLoginHelpText()}
		disabled={!data.is_enabled}
	/>
	{#if page.data?.featureFlagSettings?.jit_provisioning}
		<Checkbox
			{form}
			field="jit_provisioning_enabled"
			label={m.enableJitProvisioning()}
			helpText={m.enableJitProvisioningHelpText()}
			disabled={!data.is_enabled}
		/>
		<UserGroupSelect
			{form}
			field="default_user_groups"
			cacheLock={cacheLocks['default_user_groups']}
			bind:cachedValue={formDataCache['default_user_groups']}
			label={m.defaultUserGroups()}
			helpText={m.defaultUserGroupsHelpText()}
			disabled={!data.is_enabled || !data.jit_provisioning_enabled}
		/>
		<span class="text-orange-500 italic text-sm"
			><i class="fa-solid fa-circle-exclamation mr-1"></i>{m.defaultUserGroupsWarning()}</span
		>
	{/if}
	<Checkbox
		{form}
		field="slo_enabled"
		label={m.enableSpInitiatedSlo()}
		helpText={m.enableSpInitiatedSloHelpText()}
		disabled={!data.is_enabled}
	/>
	<RadioGroup
		{form}
		hidden={model.selectOptions['provider'].length < 2}
		field="provider"
		cacheLock={cacheLocks['provider']}
		possibleOptions={model.selectOptions['provider']}
		label={m.provider()}
		disabled={!data.is_enabled}
	/>
	{#if data.provider !== 'saml'}
		<Accordion.Item value="idp">
			<Accordion.ItemTrigger class="flex w-full items-center cursor-pointer">
				<span class="font-semibold flex-1 text-left">{m.IdPConfiguration()}</span>
				<Accordion.ItemIndicator
					class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90"
					><svg xmlns="http://www.w3.org/2000/svg" width="14px" height="14px" viewBox="0 0 448 512"
						><path
							d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
						/></svg
					></Accordion.ItemIndicator
				>
			</Accordion.ItemTrigger>
			<Accordion.ItemContent>
				<div class="p-4 space-y-4">
					<HiddenInput
						{form}
						field="provider_name"
						label={m.name()}
						disabled={!data.is_enabled}
						cacheLock={cacheLocks['provider_name']}
					/>
					<HiddenInput
						{form}
						field="provider_id"
						label={m.providerId()}
						disabled={!data.is_enabled}
						cacheLock={cacheLocks['provider_id']}
					/>
					<TextField
						{form}
						field="client_id"
						label={m.clientId()}
						helpText={m.clientIDHelpText()}
						disabled={!data.is_enabled}
						cacheLock={cacheLocks['client_id']}
					/>
					{#if showSecretField}
						<TextField
							{form}
							type="password"
							field="secret"
							label={m.secret()}
							helpText={m.secretHelpText()}
							disabled={!data.is_enabled}
							cacheLock={cacheLocks['secret']}
						/>
					{:else}
						<div
							class="w-full p-4 flex flex-row justify-evenly items-center preset-tonal-secondary"
						>
							<p>{m.clientSecretAlreadySetHelpText()}</p>
							<button
								class="btn preset-filled"
								onclick={() => {
									showSecretField = true;
									$formStore.secret = '';
								}}>{m.resetClientSecret()}</button
							>
						</div>
					{/if}
					<TextField
						{form}
						field="server_url"
						label={m.serverUrl()}
						helpText={m.oidcConfiguration()}
						disabled={!data.is_enabled}
						cacheLock={cacheLocks['server_url']}
					/>
				</div>
			</Accordion.ItemContent>
		</Accordion.Item>
		<Accordion.Item value="oidcAdvanced">
			<Accordion.ItemTrigger class="flex w-full items-center cursor-pointer">
				<span class="font-semibold flex-1 text-left">{m.advancedSettings()}</span>
				<Accordion.ItemIndicator
					class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90"
					><svg xmlns="http://www.w3.org/2000/svg" width="14px" height="14px" viewBox="0 0 448 512"
						><path
							d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
						/></svg
					></Accordion.ItemIndicator
				>
			</Accordion.ItemTrigger>
			<Accordion.ItemContent>
				<div class="p-4 space-y-4">
					<Select
						{form}
						field="token_auth_method"
						label={m.tokenAuthMethod()}
						disabled={!data.is_enabled}
						options={oidcAuthMethodOptions}
						cacheLock={cacheLocks['token_auth_method']}
						helpText={m.oidcTokenAuthMethodHelpText()}
					/>
					<Checkbox
						{form}
						field="oauth_pkce_enabled"
						label={m.oauthPKCEEnabled()}
						disabled={!data.is_enabled}
						cacheLock={cacheLocks['oauth_pkce_enabled']}
						helpText={m.oidcPKCEEnabledHelpText()}
					/>
					<Checkbox
						{form}
						field="trust_email_without_verified_claim"
						label={m.oidcTrustEmailWithoutVerifiedClaim()}
						disabled={!data.is_enabled}
						cacheLock={cacheLocks['trust_email_without_verified_claim']}
						helpText={m.oidcTrustEmailWithoutVerifiedClaimHelpText()}
					/>
					<TextField
						{form}
						field="additional_scopes"
						label={m.oidcAdditionalScopes()}
						disabled={!data.is_enabled}
						cacheLock={cacheLocks['additional_scopes']}
						helpText={m.oidcAdditionalScopesHelpText()}
					/>
					{#if page.data?.featureFlagSettings?.jit_provisioning}
						<TextField
							{form}
							field="attribute_mapping_groups"
							label={m.attributeMappingGroups()}
							helpText={m.attributeMappingGroupsHelpText()}
							disabled={!data.is_enabled}
							cacheLock={cacheLocks['attribute_mapping_groups']}
						/>
					{/if}
				</div>
			</Accordion.ItemContent>
		</Accordion.Item>
	{/if}
	{#if data.provider === 'saml'}
		<Accordion.Item value="saml">
			<Accordion.ItemTrigger class="flex w-full items-center cursor-pointer">
				<span class="font-semibold flex-1 text-left">{m.SAMLIdPConfiguration()}</span>
				<Accordion.ItemIndicator
					class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90"
					><svg xmlns="http://www.w3.org/2000/svg" width="14px" height="14px" viewBox="0 0 448 512"
						><path
							d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
						/></svg
					></Accordion.ItemIndicator
				>
			</Accordion.ItemTrigger>
			<Accordion.ItemContent>
				<div class="p-4 space-y-4">
					<TextField
						{form}
						field="idp_entity_id"
						label={m.IdPEntityID()}
						required={data.provider === 'saml'}
						disabled={!data.is_enabled}
						cacheLock={cacheLocks['idp_entity_id']}
					/>
					<p class="text-surface-600-400 text-sm">{m.fillMetadataURL()}</p>
					<TextField
						{form}
						field="metadata_url"
						label={m.metadataURL()}
						disabled={!data.is_enabled}
						cacheLock={cacheLocks['metadata_url']}
					/>
					<div class="flex items-center justify-center w-full space-x-2">
						<hr class="w-1/2 items-center bg-surface-200-800 border-0" />
						<span class="flex items-center text-surface-600-400 text-sm">{m.or()}</span>
						<hr class="w-1/2 items-center bg-surface-200-800 border-0" />
					</div>
					<p class="text-surface-600-400 text-sm">{m.fillSSOSLOURLx509cert()}</p>
					<TextField
						{form}
						field="sso_url"
						label={m.SSOURL()}
						disabled={!data.is_enabled}
						cacheLock={cacheLocks['sso_url']}
					/>
					<TextField
						{form}
						field="slo_url"
						label={m.SLOURL()}
						disabled={!data.is_enabled}
						cacheLock={cacheLocks['slo_url']}
					/>
					<TextArea
						{form}
						field="x509cert"
						label={m.x509Cert()}
						disabled={!data.is_enabled}
						cacheLock={cacheLocks['x509cert']}
					/>
				</div>
			</Accordion.ItemContent>
		</Accordion.Item>

		<Accordion.Item value="sp">
			<Accordion.ItemTrigger class="flex w-full items-center cursor-pointer">
				<span class="font-semibold flex-1 text-left">{m.SPConfiguration()}</span>
				<Accordion.ItemIndicator
					class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90"
					><svg xmlns="http://www.w3.org/2000/svg" width="14px" height="14px" viewBox="0 0 448 512"
						><path
							d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
						/></svg
					></Accordion.ItemIndicator
				>
			</Accordion.ItemTrigger>
			<Accordion.ItemContent>
				<div class="p-4">
					<TextField
						{form}
						field="sp_entity_id"
						label={m.SPEntityID()}
						required={data.provider === 'saml'}
						disabled={!data.is_enabled}
						cacheLock={cacheLocks['sp_entity_id']}
					/>
				</div>
			</Accordion.ItemContent>
		</Accordion.Item>

		<Accordion.Item value="samlAdvanced">
			<Accordion.ItemTrigger class="flex w-full items-center cursor-pointer">
				<span class="font-semibold flex-1 text-left">{m.advancedSettings()}</span>
				<Accordion.ItemIndicator
					class="transition-transform duration-200 data-[state=open]:rotate-0 data-[state=closed]:-rotate-90"
					><svg xmlns="http://www.w3.org/2000/svg" width="14px" height="14px" viewBox="0 0 448 512"
						><path
							d="M201.4 374.6c12.5 12.5 32.8 12.5 45.3 0l160-160c12.5-12.5 12.5-32.8 0-45.3s-32.8-12.5-45.3 0L224 306.7 86.6 169.4c-12.5-12.5-32.8-12.5-45.3 0s-12.5 32.8 0 45.3l160 160z"
						/></svg
					></Accordion.ItemIndicator
				>
			</Accordion.ItemTrigger>
			<Accordion.ItemContent>
				<div class="p-4 space-y-4">
					<TextField
						{form}
						field="attribute_mapping_uid"
						label={m.attributeMappingUID()}
						disabled={!data.is_enabled}
						cacheLock={cacheLocks['attribute_mapping_uid']}
					/>
					<TextField
						{form}
						field="attribute_mapping_email_verified"
						label={m.attributeMappingEmailVerified()}
						disabled={!data.is_enabled}
						cacheLock={cacheLocks['attribute_mapping_email_verified']}
					/>
					<TextField
						{form}
						field="attribute_mapping_email"
						label={m.attributeMappingEmail()}
						disabled={!data.is_enabled}
						cacheLock={cacheLocks['attribute_mapping_email']}
					/>
					{#if page.data?.featureFlagSettings?.jit_provisioning}
						<TextField
							{form}
							field="attribute_mapping_groups"
							label={m.attributeMappingGroups()}
							helpText={m.attributeMappingGroupsHelpText()}
							disabled={!data.is_enabled}
							cacheLock={cacheLocks['attribute_mapping_groups']}
						/>
					{/if}

					<Checkbox
						{form}
						field="allow_repeat_attribute_name"
						label={m.allowRepeatAttributeName()}
						disabled={!data.is_enabled}
					/>
					<Checkbox
						{form}
						field="allow_single_label_domains"
						label={m.allowSingleLabelDomains()}
						disabled={!data.is_enabled}
					/>
					<TextField
						{form}
						field="digest_algorithm"
						hidden
						label={m.digestAlgorithm()}
						disabled={!data.is_enabled}
						cacheLock={cacheLocks['digest_algorithm']}
					/>
					<Checkbox
						{form}
						field="logout_request_signed"
						hidden
						label={m.logoutRequestSigned()}
						disabled={!data.is_enabled}
					/>
					<Checkbox
						{form}
						field="logout_response_signed"
						hidden
						label={m.logoutResponseSigned()}
						disabled={!data.is_enabled}
					/>
					<Checkbox
						{form}
						field="metadata_signed"
						hidden
						label={m.metadataSigned()}
						disabled={!data.is_enabled}
					/>
					<Checkbox
						{form}
						field="name_id_encrypted"
						hidden
						label={m.nameIDEncrypted()}
						disabled={!data.is_enabled}
					/>
					<Checkbox
						{form}
						hidden
						field="reject_deprecated_algorithm"
						label={m.rejectDeprecatedAlgorithm()}
						disabled={!data.is_enabled}
					/>
					<Checkbox
						{form}
						field="reject_idp_initiated_sso"
						label={m.rejectIdPInitiatedSSO()}
						disabled={!data.is_enabled}
					/>
					<Checkbox
						{form}
						field="trust_name_id_as_email"
						label={m.samlTrustNameIdAsEmail()}
						helpText={m.samlTrustNameIdAsEmailHelpText()}
						disabled={!data.is_enabled}
					/>
					<TextField
						{form}
						field="signature_algorithm"
						hidden
						label={m.signatureAlgorithm()}
						disabled={!data.is_enabled}
						cacheLock={cacheLocks['signature_algorithm']}
					/>
					<Checkbox
						{form}
						field="want_assertion_encrypted"
						hidden
						label={m.wantAssertionEncrypted()}
						disabled={!data.is_enabled}
					/>
					<Checkbox
						{form}
						field="want_assertion_signed"
						hidden
						label={m.wantAssertionSigned()}
						disabled={!data.is_enabled}
					/>
					<Checkbox
						{form}
						field="want_attribute_statement"
						label={m.wantAttributeStatement()}
						disabled={!data.is_enabled}
					/>
					<Checkbox
						{form}
						field="want_message_signed"
						hidden
						label={m.wantMessageSigned()}
						disabled={!data.is_enabled}
					/>
					<Checkbox
						{form}
						field="want_name_id"
						label={m.wantNameID()}
						disabled={!data.is_enabled}
					/>
					<Checkbox
						{form}
						field="want_name_id_encrypted"
						hidden
						label={m.wantNameIDEncrypted()}
						disabled={!data.is_enabled}
					/>
					<Checkbox
						{form}
						field="authn_request_signed"
						helpText={m.samlAuthnRequestSignedHelpText()}
						label={m.authnRequestSigned()}
						disabled={!data.is_enabled}
					/>
					<div class="w-full p-4 flex flex-col gap-4 border rounded-md mt-1">
						<div class="flex flex-row gap-4 items-center">
							<button
								type="button"
								onclick={generateKeys}
								disabled={!data.is_enabled || !data.authn_request_signed}
								class="btn preset-filled-secondary-500">{m.generate()}</button
							>
							{#if data.is_enabled && data.authn_request_signed}
								<Anchor
									href="settings/saml/download-cert"
									class="anchor text-secondary-500"
									disabled={!data.is_enabled || !data.authn_request_signed}
								>
									{m.downloadCertificate()}
								</Anchor>
							{/if}
						</div>
						<div class="w-full grid grid-cols-1 md:grid-cols-2 gap-4">
							<TextArea
								{form}
								field="sp_x509cert"
								label={m.x509Cert()}
								helpText={m.samlCertificateHelpText()}
								disabled={!data.is_enabled || !data.authn_request_signed}
								cacheLock={cacheLocks['sp_x509cert']}
								bind:cachedValue={formDataCache['sp_x509cert']}
							/>
							{#if showPrivateKeyField}
								<TextArea
									{form}
									field="sp_private_key"
									label={m.privateKey()}
									helpText={m.samlPrivateKeyHelpText()}
									disabled={!data.is_enabled || !data.authn_request_signed}
									cacheLock={cacheLocks['sp_private_key']}
									bind:cachedValue={formDataCache['sp_private_key']}
								/>
							{:else}
								<div
									class="w-full p-4 flex flex-col text-center items-center justify-center preset-tonal-secondary gap-2"
								>
									<p>{m.spPrivateKeyAlreadySetHelpText()}</p>
									<button
										class="btn preset-filled"
										onclick={() => {
											showPrivateKeyField = true;
											$formStore.sp_private_key = '';
										}}>{m.resetSpPrivateKey()}</button
									>
								</div>
							{/if}
						</div>
					</div>
				</div>
			</Accordion.ItemContent>
		</Accordion.Item>
	{/if}
</Accordion>
