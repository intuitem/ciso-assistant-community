<script lang="ts">
	import { run } from 'svelte/legacy';

	import { Tabs } from '@skeletonlabs/skeleton-svelte';
	import type { ActionData, PageData } from './$types';
	import ActivateTOTPModal from './mfa/components/ActivateTOTPModal.svelte';
	import RegisterWebAuthnModal from './mfa/components/RegisterWebAuthnModal.svelte';

	import ConfirmModal from '#lib/components/Modals/ConfirmModal.svelte';
	import { refreshAll } from '$app/navigation';
	import { page } from '$app/state';
	import {
		formatDate,
		sampleDateForPreference,
		type DateFormatPreference
	} from '#lib/utils/datetime.js';
	import ExperiencePicker from '#lib/components/PageHelp/ExperiencePicker.svelte';
	import type { Experience } from '#lib/utils/page-help.js';
	import { m } from '#paraglide/messages.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { getLocale } from '#paraglide/runtime.js';
	import { setTheme, type ThemeMode } from '#lib/utils/theme.js';
	import { defaults } from 'sveltekit-superforms';
	import { zod4 as zod } from 'sveltekit-superforms/adapters';
	import { z } from 'zod';
	import ListRecoveryCodesModal from './mfa/components/ListRecoveryCodesModal.svelte';
	import { recoveryCodes } from './mfa/utils/stores';
	import {
		getModalStore,
		type ModalComponent,
		type ModalSettings,
		type ModalStore
	} from '#lib/components/Modals/stores.js';
	import CreatePatModal from './pat/components/CreatePATModal.svelte';
	import { getFeatureFlagGroups } from '#lib/utils/feature-flag-groups.js';
	import FeatureFlagGroupList from '#lib/components/Forms/FeatureFlagGroupList.svelte';

	interface Props {
		data: PageData;
		form: ActionData;
	}

	let { data, form }: Props = $props();

	const modalStore: ModalStore = getModalStore();

	function modalActivateTOTP(totp: Record<string, any>): void {
		const modalComponent: ModalComponent = {
			ref: ActivateTOTPModal,
			props: {
				_form: data.activateTOTPForm,
				formAction: '?/activateTOTP',
				totp
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			// Data
			title: m.activateTOTPTitle(),
			body: m.activateTOTPMessage()
		};
		modalStore.trigger(modal);
	}

	function modalConfirm(action: string): void {
		const modalComponent: ModalComponent = {
			ref: ConfirmModal,
			props: {
				debug: false,
				formAction: action
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			// Data
			title: m.confirmModalTitle(),
			body: m.disableTOTPConfirm()
		};
		modalStore.trigger(modal);
	}

	function modalListRecoveryCodes(): void {
		const recoveryCodesModalComponent: ModalComponent = {
			ref: ListRecoveryCodesModal
		};
		const recoveryCodesModal: ModalSettings = {
			type: 'component',
			component: recoveryCodesModalComponent,
			// Data
			title: m.recoveryCodes(),
			body: m.listRecoveryCodesHelpText()
		};
		modalStore.trigger(recoveryCodesModal);
	}

	let group = $state('security');

	const dateFormatOptions: { value: DateFormatPreference; label: string }[] = [
		{ value: 'auto', label: m.dateFormatAuto() },
		{ value: 'iso', label: m.dateFormatIso() },
		{ value: 'ddmmyyyy', label: m.dateFormatDdmmyyyy() },
		{ value: 'mmddyyyy', label: m.dateFormatMmddyyyy() },
		{ value: 'long_dmy', label: m.dateFormatLongDmy() },
		{ value: 'long_mdy', label: m.dateFormatLongMdy() }
	];

	let dateFormat = $state(
		(page.data.user?.preferences?.date_format as DateFormatPreference) ?? 'auto'
	);

	async function handleDateFormatChange(event: Event) {
		const value = (event.target as HTMLSelectElement).value as DateFormatPreference;
		const previous = dateFormat;
		dateFormat = value;
		try {
			const response = await fetch('/fe-api/user-preferences', {
				method: 'PATCH',
				body: JSON.stringify({ date_format: value })
			});
			if (!response.ok) {
				dateFormat = previous;
				return;
			}
			await refreshAll();
		} catch {
			dateFormat = previous;
		}
	}

	const themeOptions: { value: ThemeMode; label: string }[] = [
		{ value: 'light', label: m.themeLight() },
		{ value: 'dark', label: m.themeDark() },
		{ value: 'system', label: m.themeSystem() }
	];

	let theme = $state((page.data.user?.preferences?.ui?.theme as ThemeMode) ?? 'system');

	const landingOptions = [
		{ value: '', label: m.useOrganizationDefault() },
		{ value: 'analytics', label: m.analytics() },
		{ value: 'respondent', label: m.respondentMode() },
		{ value: 'portal', label: m.portals() }
	];
	let landing = $state((page.data.user?.preferences?.ui?.landing as string) ?? '');

	async function handleLandingChange(event: Event) {
		const value = (event.target as HTMLSelectElement).value;
		const previous = landing;
		landing = value;
		try {
			const response = await fetch('/fe-api/user-preferences', {
				method: 'PATCH',
				body: JSON.stringify({ ui: { landing: value } })
			});
			if (!response.ok) {
				landing = previous;
				return;
			}
			await refreshAll();
		} catch {
			landing = previous;
		}
	}

	let experience = $state(page.data.user?.preferences?.ui?.experience as Experience | undefined);

	async function handleExperienceChange(value: Experience) {
		const previous = experience;
		experience = value;
		const response = await fetch('/fe-api/user-preferences', {
			method: 'PATCH',
			body: JSON.stringify({ ui: { experience: value } })
		}).catch(() => null);
		if (response?.ok) await refreshAll();
		else experience = previous;
	}

	// Derived, not read once: every toggle ends in `refreshAll()`.
	const hideableFlags: string[] = $derived(data.moduleVisibility?.hideable ?? []);
	const moduleGroups = $derived(getFeatureFlagGroups(hideableFlags));

	// Un-narrowed, so "your organisation disabled it" can be told apart from "you
	// hid it" — false in `flags` either way.
	const instanceFlags: Record<string, boolean> = $derived(data.moduleVisibility?.instance ?? {});

	// Seeded once, then owned locally so a toggle paints before the round-trip.
	let moduleVisible = $state(
		Object.fromEntries(
			(data.moduleVisibility?.hideable ?? []).map((flag: string) => [
				flag,
				!(data.moduleVisibility?.hidden ?? []).includes(flag)
			])
		)
	);
	// A count, not a flag: a toggle and a reset can overlap, and the backend merges
	// each sparse PATCH read-modify-save, so a write started mid-flight can lose
	// the first. Blocking every control while any is pending orders them.
	let modulePendingWrites = $state(0);
	const moduleBusy = $derived(modulePendingWrites > 0);

	function availableOnInstance(flag: string): boolean {
		return instanceFlags[flag] === true;
	}

	// Absent means visible: the stored form is sparse, and a flag added to
	// `hideable` by a later refresh has no local value yet.
	function isModuleVisible(flag: string): boolean {
		return moduleVisible[flag] !== false;
	}

	// Both sides of the ratio count only what this user can act on, so someone who
	// has hidden nothing reads "9 of 9" rather than a total they cannot reach.
	const availableModuleCount = $derived(hideableFlags.filter(availableOnInstance).length);
	const visibleModuleCount = $derived(
		hideableFlags.filter((flag) => availableOnInstance(flag) && isModuleVisible(flag)).length
	);

	// What the reset would undo, hence not `visibleModuleCount === hideableFlags
	// .length`: an organisation-disabled module is nothing this user can reset.
	const hiddenByUserCount = $derived(
		hideableFlags.filter((flag) => moduleVisible[flag] === false).length
	);

	async function saveModulePreferences(patch: Record<string, boolean>, rollback: () => void) {
		modulePendingWrites += 1;
		try {
			let response: Response;
			try {
				response = await fetch('/fe-api/user-preferences', {
					method: 'PATCH',
					body: JSON.stringify({ feature_flags: patch })
				});
			} catch {
				rollback();
				return;
			}
			if (!response.ok) {
				rollback();
				return;
			}
			// Past this point the write landed, so a failed reload leaves the rest
			// of the tree stale — rolling the toggle back would make it wrong.
			// Sidebar, palette and flagged tables are built server-side from the
			// effective flags, hence the reload at all.
			await refreshAll().catch(() => {});
		} finally {
			modulePendingWrites -= 1;
		}
	}

	async function handleModuleChange(flag: string, visible: boolean) {
		const previous = moduleVisible[flag];
		moduleVisible[flag] = visible;
		await saveModulePreferences({ [flag]: visible }, () => {
			moduleVisible[flag] = previous;
		});
	}

	async function resetModulesToOrganization() {
		const previous = { ...moduleVisible };
		// Every hideable flag sent as visible: the backend drops a `true` instead of
		// storing it, so each one goes back to following the organization.
		const patch = Object.fromEntries(hideableFlags.map((flag) => [flag, true]));
		moduleVisible = patch;
		await saveModulePreferences(patch, () => {
			moduleVisible = previous;
		});
	}

	// setTheme applies the theme immediately and persists it to the backend (ui.theme).
	function handleThemeChange(event: Event) {
		theme = (event.target as HTMLSelectElement).value as ThemeMode;
		setTheme(theme);
	}
	function modalPATCreateForm(): void {
		const modalComponent: ModalComponent = {
			ref: CreatePatModal,
			props: {
				form: data.personalAccessTokenCreateForm
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			// Data
			title: m.generateNewPersonalAccessToken()
		};
		modalStore.trigger(modal);
	}

	function modalConfirmPATDelete(id: string): void {
		const modalComponent: ModalComponent = {
			ref: ConfirmModal,
			props: {
				_form: defaults({ id }, zod(z.object({ id: z.string() }))),
				schema: zod(z.object({ id: z.string() })),
				id: id,
				debug: false,
				formAction: '?/deletePAT'
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			// Data
			title: m.confirmModalTitle(),
			body: m.personalAccessTokenDeleteConfirm()
		};
		modalStore.trigger(modal);
	}

	function modalConfirmConnectedAppRevoke(id: string, name: string): void {
		const modalComponent: ModalComponent = {
			ref: ConfirmModal,
			props: {
				_form: defaults({ id }, zod(z.object({ id: z.string() }))),
				schema: zod(z.object({ id: z.string() })),
				id: id,
				debug: false,
				formAction: '?/revokeConnectedApp'
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			title: m.confirmModalTitle(),
			body: m.connectedAppRevokeConfirm({ name })
		};
		modalStore.trigger(modal);
	}

	function modalRegisterWebAuthn(): void {
		const modalComponent: ModalComponent = {
			ref: RegisterWebAuthnModal,
			props: {
				creationOptions: data.webauthnCreationOptions,
				formAction: '?/registerWebAuthn'
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			title: m.addSecurityKey(),
			body: m.securityKeyDescription()
		};
		modalStore.trigger(modal);
	}

	function modalConfirmRemoveWebAuthn(id: number): void {
		const modalComponent: ModalComponent = {
			ref: ConfirmModal,
			props: {
				_form: defaults({ id }, zod(z.object({ id: z.number() }))),
				schema: zod(z.object({ id: z.number() })),
				id: id,
				debug: false,
				formAction: '?/removeWebAuthn'
			}
		};
		const modal: ModalSettings = {
			type: 'component',
			component: modalComponent,
			title: m.confirmModalTitle(),
			body: m.removeSecurityKeyConfirm()
		};
		modalStore.trigger(modal);
	}

	let hasTOTP = $derived(
		data.authenticators.some((auth: { type: string }) => auth.type === 'totp')
	);
	run(() => {
		$recoveryCodes =
			form && Object.hasOwn(form, 'recoveryCodes') ? form.recoveryCodes : data.recoveryCodes;
	});
	const mcpUrl = $derived(`${page.url.origin}/mcp`);
</script>

<Tabs
	value={group}
	onValueChange={(e) => {
		group = e.value;
	}}
>
	<Tabs.List>
		<Tabs.Trigger value="security"
			><i class="fa-solid fa-shield-halved mr-2"></i>{m.securitySettings()}</Tabs.Trigger
		>
		<Tabs.Trigger value="preferences"
			><i class="fa-solid fa-sliders mr-2"></i>{m.preferencesSettings()}</Tabs.Trigger
		>
		{#if moduleGroups.length > 0}
			<Tabs.Trigger value="modules"
				><i class="fa-solid fa-table-cells-large mr-2"></i>{m.moduleVisibility()}</Tabs.Trigger
			>
		{/if}
		<Tabs.Indicator />
	</Tabs.List>
	<Tabs.Content value="security">
		<div class="p-4 flex flex-col space-y-4">
			<div class="flex flex-col">
				<h3 class="h3 font-medium">{m.securitySettings()}</h3>
				<p class="text-sm text-surface-800-200">{m.securitySettingsDescription()}</p>
			</div>
			<hr />
			<div class="flow-root">
				<dl class="-my-3 divide-y divide-surface-100-900 text-sm">
					<div class="grid grid-cols-1 gap-1 py-3 sm:grid-cols-3 sm:gap-4">
						<dt class="font-medium">{m.multiFactorAuthentication()}</dt>
						<dd class="text-surface-900-100 sm:col-span-2">
							<div class="card p-4 bg-inherit w-fit flex flex-col space-y-3">
								<div class="flex flex-col space-y-2">
									<span class="flex flex-row justify-between text-xl">
										<i class="fa-solid fa-mobile-screen-button"></i>
										{#if hasTOTP}
											<i class="fa-solid fa-circle-check text-success-600-400"></i>
										{/if}
									</span>
									<span class="flex flex-row space-x-2">
										<h6 class="h6 text-typo-base-light">{m.authenticatorApp()}</h6>
										<p class="badge h-fit preset-tonal-secondary">{m.recommended()}</p>
									</span>
									<p class="text-sm text-surface-800-200 max-w-[50ch]">
										{m.authenticatorAppDescription()}
									</p>
								</div>
								<div class="flex flex-wrap justify-between gap-2">
									{#if hasTOTP}
										<button
											class="btn preset-outlined-surface-500 w-fit"
											onclick={(_) => modalConfirm('?/deactivateTOTP')}>{m.disableTOTP()}</button
										>
										{#if data.recoveryCodes}
											<button
												class="btn preset-outlined-surface-500 w-fit"
												onclick={(_) => modalListRecoveryCodes()}>{m.listRecoveryCodes()}</button
											>
										{/if}
									{:else}
										<button
											class="btn preset-outlined-surface-500 w-fit"
											onclick={(_) => modalActivateTOTP(data.totp)}>{m.enableTOTP()}</button
										>
									{/if}
								</div>
							</div>
						</dd>
					</div>
				</dl>
				<dl class="-my-3 divide-y divide-surface-100-900 text-sm">
					<div class="grid grid-cols-1 gap-1 py-3 sm:grid-cols-3 sm:gap-4">
						<dt class="font-medium">{m.securityKeys()}</dt>
						<dd class="text-surface-900-100 sm:col-span-2">
							<div class="card p-4 bg-inherit w-fit flex flex-col space-y-3">
								<div class="flex flex-col space-y-2">
									<span class="flex flex-row justify-between text-xl">
										<i class="fa-solid fa-fingerprint"></i>
										{#if data.webauthnCredentials.length > 0}
											<i class="fa-solid fa-circle-check text-success-600-400"></i>
										{/if}
									</span>
									<span class="flex flex-row space-x-2">
										<h6 class="h6 text-typo-base-light">{m.securityKeys()}</h6>
									</span>
									<p class="text-sm text-surface-800-200 max-w-[50ch]">
										{m.securityKeyDescription()}
									</p>
								</div>
								{#if data.webauthnCredentials.length > 0}
									<ul class="flex flex-col gap-2">
										{#each data.webauthnCredentials as credential}
											<li class="flex flex-row justify-between items-center card p-3 bg-inherit">
												<span class="flex flex-col">
													<p class="font-medium">{credential.name}</p>
													<p class="text-xs text-surface-600-400">
														{formatDate(new Date(credential.created_at * 1000), false, getLocale())}
													</p>
												</span>
												<button
													onclick={() => modalConfirmRemoveWebAuthn(credential.id)}
													class="cursor-pointer hover:text-primary-500"
													aria-label={m.removeSecurityKey()}
												>
													<i class="fa-solid fa-trash"></i>
												</button>
											</li>
										{/each}
									</ul>
								{:else}
									<p class="text-sm text-surface-600-400">{m.noSecurityKeysRegistered()}</p>
								{/if}
								<div class="flex flex-wrap gap-2">
									{#if data.webauthnCreationOptions}
										<button
											class="btn preset-outlined-surface-500 w-fit"
											onclick={() => modalRegisterWebAuthn()}
										>
											{m.addSecurityKey()}
										</button>
									{/if}
								</div>
							</div>
						</dd>
					</div>
				</dl>
				{#if data.patAllowed}
					<dl class="-my-3 divide-y divide-surface-100-900 text-sm">
						<div class="grid grid-cols-1 gap-1 py-3 sm:grid-cols-3 sm:gap-4">
							<dt class="font-medium">{m.personalAccessTokens()}</dt>
							<dd class="text-surface-900-100 sm:col-span-2">
								<div class="card p-4 bg-inherit w-fit flex flex-col space-y-3">
									<div class="flex flex-col space-y-2">
										<span class="flex flex-row justify-between text-xl">
											<i class="fa-solid fa-key"></i>
											{#if hasTOTP}
												<i class="fa-solid fa-circle-check text-success-500-400-token"></i>
											{/if}
										</span>
										<span class="flex flex-row space-x-2">
											<h6 class="h6 text-token">{m.personalAccessTokens()}</h6>
										</span>
										<p class="text-sm text-surface-800-200 max-w-[65ch]">
											{m.personalAccessTokensDescription()}
										</p>
										<div class="card p-4 preset-tonal-warning max-w-[65ch]">
											<i class="fa-solid fa-warning mr-2 text-warning-900-5"></i>
											{m.personalAccessTokenCreateWarning()}
										</div>
										{@render allowedIpsHint()}
									</div>
									<div class="flex flex-col gap-2">
										<ul class="max-h-72 overflow-y-scroll">
											{#each data.personalAccessTokens as pat}
												<li class="flex flex-row justify-between card p-4 bg-inherit">
													<span class="grid grid-rows-1 grid-cols-2 w-full">
														<p>
															{pat.name}
														</p>
														<p>
															{m.expiresOn({
																date: formatDate(new Date(pat.expiry), false, getLocale())
															})}
														</p>
													</span>
													<button
														onclick={(_) => {
															modalConfirmPATDelete(pat.digest);
														}}
														aria-label={m.deletePersonalAccessToken()}
														title={m.deletePersonalAccessToken()}
														class="cursor-pointer hover:text-primary-500"
														data-testid="tablerow-delete-button"
														><i class="fa-solid fa-trash"></i></button
													>
												</li>
											{/each}
										</ul>
										<button class="btn preset-outlined w-fit" onclick={(_) => modalPATCreateForm()}>
											{m.generateNewPersonalAccessToken()}
										</button>
									</div>
								</div>
							</dd>
						</div>
					</dl>
				{:else if data.patBlocked}
					<dl class="-my-3 divide-y divide-surface-100-900 text-sm">
						<div class="grid grid-cols-1 gap-1 py-3 sm:grid-cols-3 sm:gap-4">
							<dt class="font-medium">{m.personalAccessTokens()}</dt>
							<dd class="text-surface-900-100 sm:col-span-2">
								<p
									class="card preset-tonal-surface p-3 text-sm flex gap-2 max-w-[65ch]"
									data-testid="personal-access-tokens-not-allowed"
								>
									<i class="fa-solid fa-circle-info mt-0.5"></i>
									<span>{m.errorPatNotAllowed()}</span>
								</p>
							</dd>
						</div>
					</dl>
				{/if}
				<!-- kept while the flag is off if apps remain, so they can still be revoked -->
				{#if page.data.featureflags?.mcp || data.connectedApps?.length}
					<dl class="-my-3 divide-y divide-surface-100-900 text-sm">
						<div class="grid grid-cols-1 gap-1 py-3 sm:grid-cols-3 sm:gap-4">
							<dt class="font-medium">{m.connectedApps()}</dt>
							<dd class="text-surface-900-100 sm:col-span-2">
								<div class="card p-4 bg-inherit w-fit flex flex-col space-y-3">
									<div class="flex flex-col space-y-2">
										<span class="text-xl"><i class="fa-solid fa-plug"></i></span>
										<h6 class="h6 text-token">{m.connectedApps()}</h6>
										<p class="text-sm text-surface-800-200 max-w-[65ch]">
											{m.connectedAppsDescription()}
										</p>
									</div>
									{#if page.data.featureflags?.mcp && page.data.user?.can_connect_apps}
										<div class="flex flex-col space-y-1 max-w-[65ch]">
											<span class="text-sm font-medium">{m.mcpServerUrl()}</span>
											<div class="flex items-center gap-2">
												<code
													class="card preset-tonal-surface px-2 py-1 text-sm"
													data-testid="mcp-server-url">{mcpUrl}</code
												>
												<button
													type="button"
													onclick={() => navigator.clipboard?.writeText(mcpUrl)}
													class="btn btn-sm preset-tonal"
													title={m.copy()}
													aria-label={m.copy()}><i class="fa-solid fa-copy"></i></button
												>
											</div>
											<p class="text-xs text-surface-600-400">{m.mcpServerUrlHelp()}</p>
										</div>
										{@render allowedIpsHint()}
									{/if}
									{#if !page.data.user?.can_connect_apps}
										<p
											class="card preset-tonal-surface p-3 text-sm flex gap-2 max-w-[65ch]"
											data-testid="connected-apps-not-allowed"
										>
											<i class="fa-solid fa-circle-info mt-0.5"></i>
											<span>{m.connectAppsNotAllowed()}</span>
										</p>
									{:else if data.connectedApps === null}
										<p class="text-sm text-error-500">{m.connectedAppsLoadError()}</p>
									{:else if data.connectedApps.length === 0}
										<p class="text-sm text-surface-600-400">{m.noConnectedApps()}</p>
									{:else}
										<table class="table-auto w-full text-sm" data-testid="connected-apps-table">
											<thead>
												<tr class="text-left border-b border-surface-200-800">
													<th class="py-2 pr-4">{m.connectedAppName()}</th>
													<th class="py-2 pr-4">{m.connectedAppRedirectsTo()}</th>
													<th class="py-2 pr-4">{m.connectedAppAllowedActions()}</th>
													<th class="py-2 pr-4">{m.connectedAppLastUsed()}</th>
													<th class="py-2"></th>
												</tr>
											</thead>
											<tbody>
												{#each data.connectedApps as app (app.client_id)}
													<tr class="border-b border-surface-100-900 align-top">
														<td class="py-2 pr-4">
															<p class="font-medium">{app.name}</p>
														</td>
														<td class="py-2 pr-4">
															{#each app.redirect_hosts as host}
																<code class="block">{host}</code>
															{/each}
														</td>
														<td class="py-2 pr-4">
															{#if app.profile}
																<ul class="list-disc list-inside">
																	{#each app.profile.actions as action}
																		<li>{safeTranslate(action)}</li>
																	{/each}
																</ul>
															{:else}
																<span class="text-surface-600-400">--</span>
															{/if}
														</td>
														<td class="py-2 pr-4">
															{#if app.last_used_at}
																{formatDate(new Date(app.last_used_at), true, getLocale())}
															{:else}
																<span class="text-surface-600-400">{m.connectedAppNeverUsed()}</span
																>
															{/if}
														</td>
														<td class="py-2">
															<button
																onclick={(_) =>
																	modalConfirmConnectedAppRevoke(app.client_id, app.name)}
																aria-label={m.revokeConnectedApp()}
																title={m.revokeConnectedApp()}
																class="cursor-pointer hover:text-error-500"
																data-testid="connected-app-revoke-button"
																><i class="fa-solid fa-trash"></i></button
															>
														</td>
													</tr>
												{/each}
											</tbody>
										</table>
									{/if}
								</div>
							</dd>
						</div>
					</dl>
				{/if}
			</div>
		</div>
	</Tabs.Content>
	<Tabs.Content value="preferences">
		<div class="p-4 flex flex-col space-y-4">
			<div class="flex flex-col">
				<h3 class="h3 font-medium">{m.preferencesSettings()}</h3>
				<p class="text-sm text-surface-800-200">{m.preferencesSettingsDescription()}</p>
			</div>
			<hr />
			<div class="flow-root">
				<dl class="-my-3 divide-y divide-surface-100-900 text-sm">
					<div class="grid grid-cols-1 gap-1 py-3 sm:grid-cols-3 sm:gap-4">
						<dt class="font-medium">{m.theme()}</dt>
						<dd class="text-surface-900-100 sm:col-span-2">
							<div class="flex flex-col space-y-2 max-w-[40ch]">
								<p class="text-sm text-surface-800-200">{m.themeDescription()}</p>
								<select
									class="select"
									data-testid="theme-select"
									value={theme}
									onchange={handleThemeChange}
								>
									{#each themeOptions as option}
										<option value={option.value}>{option.label}</option>
									{/each}
								</select>
							</div>
						</dd>
					</div>
				</dl>
				<dl class="-my-3 divide-y divide-surface-100-900 text-sm">
					<div class="grid grid-cols-1 gap-1 py-3 sm:grid-cols-3 sm:gap-4">
						<dt class="font-medium">{m.dateFormat()}</dt>
						<dd class="text-surface-900-100 sm:col-span-2">
							<div class="flex flex-col space-y-2 max-w-[40ch]">
								<p class="text-sm text-surface-800-200">{m.dateFormatDescription()}</p>
								<select
									class="select"
									data-testid="date-format-select"
									value={dateFormat}
									onchange={handleDateFormatChange}
								>
									{#each dateFormatOptions as option}
										<option value={option.value}>{option.label}</option>
									{/each}
								</select>
								<p class="text-xs text-surface-600-400">
									{sampleDateForPreference(dateFormat, getLocale())}
								</p>
							</div>
						</dd>
					</div>
				</dl>
				<dl class="-my-3 divide-y divide-surface-100-900 text-sm">
					<div class="grid grid-cols-1 gap-1 py-3 sm:grid-cols-3 sm:gap-4">
						<dt class="font-medium">{m.defaultLanding()}</dt>
						<dd class="text-surface-900-100 sm:col-span-2">
							<div class="flex flex-col space-y-2 max-w-[40ch]">
								<p class="text-sm text-surface-800-200">{m.defaultLandingHelpText()}</p>
								<select class="select" value={landing} onchange={handleLandingChange}>
									{#each landingOptions as option}
										<option value={option.value}>{option.label}</option>
									{/each}
								</select>
							</div>
						</dd>
					</div>
					{#if !data.user?.is_third_party}
						<div class="grid grid-cols-1 gap-1 py-3 sm:grid-cols-3 sm:gap-4">
							<dt class="font-medium">{m.experienceSetting()}</dt>
							<dd class="space-y-2 text-surface-900-100 sm:col-span-2">
								<p class="text-sm text-surface-800-200">{m.experienceQuestion()}</p>
								<ExperiencePicker value={experience} onselect={handleExperienceChange} />
							</dd>
						</div>
					{/if}
				</dl>
			</div>
		</div>
	</Tabs.Content>
	{#if moduleGroups.length > 0}
		<Tabs.Content value="modules">
			<div class="p-4 flex flex-col space-y-4">
				<div class="flex flex-col">
					<h3 class="h3 font-medium">{m.moduleVisibility()}</h3>
					<p class="text-sm text-surface-800-200">{m.moduleVisibilityDescription()}</p>
				</div>
				<hr />
				<div class="flex flex-wrap items-center gap-3">
					<span class="text-sm text-surface-600-400">
						{m.modulesVisibleCount({
							count: visibleModuleCount,
							total: availableModuleCount
						})}
					</span>
					<button
						type="button"
						class="btn btn-sm preset-tonal ml-auto"
						data-testid="reset-module-visibility"
						disabled={moduleBusy || hiddenByUserCount === 0}
						onclick={resetModulesToOrganization}
					>
						<i class="fa-solid fa-rotate-left mr-1"></i>{m.resetToOrganizationSettings()}
					</button>
				</div>
				<FeatureFlagGroupList
					groups={moduleGroups}
					accent="tertiary"
					isEnabled={(field) => availableOnInstance(field) && isModuleVisible(field)}
					isDisabled={(field) => !availableOnInstance(field) || moduleBusy}
					tooltipFor={(field) =>
						availableOnInstance(field) ? undefined : m.moduleDisabledByOrganization()}
					onToggle={handleModuleChange}
				/>
			</div>
		</Tabs.Content>
	{/if}
</Tabs>

{#snippet allowedIpsHint()}
	{#if page.data.featureflags?.infra_config_management}
		<p
			class="card preset-tonal-surface p-3 text-sm flex gap-2 max-w-[65ch]"
			data-testid="api-allowed-ips-hint"
		>
			<i class="fa-solid fa-circle-info mt-0.5"></i>
			<span>{m.apiAllowedIpsHint()}</span>
		</p>
	{/if}
{/snippet}
