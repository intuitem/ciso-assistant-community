<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { page } from '$app/state';
	import { m } from '#paraglide/messages.js';
	import { getLocale } from '#paraglide/runtime.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { fullScreen } from '#lib/utils/stores.js';
	import type { Experience } from '#lib/utils/page-help.js';
	import { flagsAfterPreset, menuPreview, rankPresets, type Goal } from '#lib/utils/setup.js';
	import { offersExcelImport } from '#lib/utils/setup-import.js';
	import Logo from '#lib/components/Logo/Logo.svelte';
	import ExperiencePicker from '#lib/components/PageHelp/ExperiencePicker.svelte';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	const STEPS = [1, 2, 3];

	const goals: { value: Goal; icon: string; label: string; help: string }[] = [
		{
			value: 'basics',
			icon: 'fa-shield-halved',
			label: m.setupGoalBasics(),
			help: m.setupGoalBasicsHelp()
		},
		{
			value: 'cert',
			icon: 'fa-certificate',
			label: m.setupGoalCert(),
			help: m.setupGoalCertHelp()
		},
		{
			value: 'reg',
			icon: 'fa-scale-balanced',
			label: m.setupGoalReg(),
			help: m.setupGoalRegHelp()
		},
		{
			value: 'risk',
			icon: 'fa-magnifying-glass-chart',
			label: m.setupGoalRisk(),
			help: m.setupGoalRiskHelp()
		},
		{
			value: 'vendor',
			icon: 'fa-handshake',
			label: m.setupGoalVendor(),
			help: m.setupGoalVendorHelp()
		},
		...(offersExcelImport
			? [
					{
						value: 'import' as const,
						icon: 'fa-file-excel',
						label: m.setupGoalImport(),
						help: m.setupGoalImportHelp()
					}
				]
			: []),
		{ value: 'demo', icon: 'fa-binoculars', label: m.setupGoalDemo(), help: m.setupGoalDemoHelp() }
	];

	const regions = new Intl.DisplayNames([getLocale()], { type: 'region' });
	const countries: Record<string, string> = {
		BELGIUM: regions.of('BE')!,
		FRANCE: regions.of('FR')!,
		GERMANY: regions.of('DE')!,
		HUNGARY: regions.of('HU')!,
		UK: regions.of('GB')!,
		US: regions.of('US')!
	};
	const sectors: Record<string, string> = {
		FINANCE: m.setupSectorFinance(),
		GOVERNMENT: m.setupSectorGovernment(),
		HEALTH: m.setupSectorHealth(),
		CLOUD: m.setupSectorCloud()
	};
	const matchNames: Record<string, string> = {
		...countries,
		...sectors,
		EU: m.setupMatchEu(),
		SMB: m.setupMatchSmall()
	};

	let step = $state(1);
	let goal = $state<Goal>('basics');
	let organisation = $state({ country: '', sector: '', size: '' });
	let picked = $state<string | null>(null);
	let experience: Experience = $state(data.user?.preferences?.ui?.experience ?? 'new');
	let name = $state('');
	let domain = $state('');
	let busy = $state(false);
	let error = $state('');
	let heading: HTMLHeadingElement | undefined = $state();

	const ranking = $derived(rankPresets(data.presets, goal, organisation));
	// Nothing is preselected without a good reason: the first of the list may suit another country.
	const preset = $derived(
		ranking.choices.length === 1
			? ranking.choices[0].preset
			: ranking.choices.find((choice) => choice.preset.id === (picked ?? ranking.recommended))
					?.preset
	);
	const asksOrganisation = $derived(['basics', 'cert', 'reg'].includes(goal));
	const available = $derived(goal === 'demo' || ranking.choices.length > 0);

	// The menu belongs to everyone here: once it is in use, a goal only adds to it.
	const isNewInstance = data.user.accessible_domains.length === 0;
	let adaptMenu = $state(true);
	const flags = $derived(page.data.featureflags ?? {});
	const previewed = $derived(goal === 'demo' ? undefined : (preset ?? ranking.choices[0]?.preset));
	const nextFlags = $derived(
		previewed ? flagsAfterPreset(flags, previewed, !isNewInstance) : flags
	);
	const changesMenu = $derived(Object.keys(flags).some((flag) => flags[flag] !== nextFlags[flag]));
	const menu = $derived(
		menuPreview(adaptMenu ? nextFlags : flags, data.user, experience === 'new')
	);
	const menuNote = $derived(
		!adaptMenu || !changesMenu
			? m.setupMenuUnchanged()
			: isNewInstance
				? m.setupMenuNote()
				: m.setupMenuAdded()
	);

	const created = $derived.by(() => {
		if (goal === 'demo') {
			return [
				[m.setupMadeDemo(), m.setupMadeDemoHelp()],
				[m.setupMadeDemoDomain(), m.setupMadeDemoDomainHelp()]
			];
		}
		const types = new Set(preset?.scaffolded_objects.map((object) => object.type));
		const items = [[m.setupMadeJourney(), m.setupMadeJourneyHelp()]];
		if (types.delete('compliance_assessment')) {
			items.push([m.setupMadeAudit(), m.setupMadeAuditHelp()]);
		}
		if (preset?.creates_controls) items.push([m.setupMadeControls(), m.setupMadeControlsHelp()]);
		if (types.delete('risk_assessment')) items.push([m.setupMadeRisk(), m.setupMadeRiskHelp()]);
		if (types.delete('asset')) items.push([m.setupMadeAssets(), m.setupMadeAssetsHelp()]);
		if (types.delete('entity')) items.push([m.setupMadeVendors(), m.setupMadeVendorsHelp()]);
		types.delete('risk_scenario');
		if (types.size > 0) items.push([m.setupMadeOther(), m.setupMadeOtherHelp()]);
		return items;
	});

	onMount(() => {
		fullScreen.set(true);
		return () => fullScreen.set(false);
	});

	async function goTo(target: number) {
		step = target;
		error = '';
		await tick();
		heading?.focus();
	}

	function savePreferences(ui: Record<string, unknown>) {
		return fetch('/fe-api/user-preferences', {
			method: 'PATCH',
			body: JSON.stringify({ ui: { onboarding_dismissed: true, ...ui } })
		}).catch(() => null);
	}

	async function leaveFor(href: string) {
		await savePreferences({});
		window.location.href = href;
	}

	function errorMessage(body: any): string {
		const detail = body?.error ?? body;
		if (detail === 'demoDataAlreadyLoaded') return m.demoDataAlreadyImported();
		if (detail === 'demoDomainNameTaken') return m.demoDomainNameTaken();
		if (typeof detail === 'string') return safeTranslate(detail);
		// The form already checks the rest: only a domain with the same name is left.
		if (detail?.name) return m.nameDuplicate();
		if (detail && typeof detail === 'object') {
			return Object.values(detail)
				.flat()
				.map((message) => safeTranslate(String(message)))
				.join(' ');
		}
		return m.setupFailed();
	}

	async function create() {
		busy = true;
		error = '';
		try {
			const response =
				goal === 'demo'
					? await fetch('/folders/import-dummy/', { method: 'POST' })
					: await fetch('/presets/apply', {
							method: 'POST',
							headers: { 'Content-Type': 'application/json' },
							body: JSON.stringify({
								preset_id: preset?.id,
								...(domain ? { folder_id: domain } : { folder_name: name.trim() }),
								create_objects: true,
								apply_feature_flags: adaptMenu,
								keep_enabled_modules: !isNewInstance
							})
						});
			const body = await response.json().catch(() => null);
			if (!response.ok) {
				error = errorMessage(body);
				busy = false;
				return;
			}
			await savePreferences({ experience });
			// A full load, so that the menu follows the new settings.
			window.location.href = goal === 'demo' ? '/analytics' : `/journeys/${body.journey_id}`;
		} catch {
			error = m.setupFailed();
			busy = false;
		}
	}

	function submit(event: SubmitEvent) {
		event.preventDefault();
		// The import page has its own steps, and asks for the first domain if there is none.
		if (goal === 'import') {
			busy = true;
			leaveFor('/experimental/data-import');
			return;
		}
		if (step === 2 && goal !== 'demo' && !preset) {
			error = m.setupPickOne();
			return;
		}
		if (step < STEPS.length) goTo(step + 1);
		else create();
	}

	const choiceClass = (on: boolean) =>
		on
			? 'border-indigo-600 bg-violet-50 dark:border-indigo-400 dark:bg-indigo-950'
			: 'border-surface-200-800 bg-surface-50-950 hover:border-indigo-300 dark:hover:border-indigo-700';
</script>

<!-- Covers the app shell from the first paint; the store then takes it out of the tab order. -->
<div class="fixed inset-0 z-[80] overflow-y-auto scroll-pb-28 bg-surface-50-950">
	<div class="flex min-h-full flex-wrap">
		<form
			onsubmit={submit}
			class="flex min-w-0 flex-[999_1_560px] flex-col gap-7 px-5 pt-6 md:px-10 xl:px-16"
		>
			<div class="flex flex-wrap items-center justify-between gap-3">
				<Logo height={72} width={144} />
				<button
					type="button"
					onclick={() => leaveFor('/')}
					disabled={busy}
					data-testid="setup-skip"
					class="min-h-8 text-sm font-medium text-surface-600-400 hover:underline cursor-pointer"
				>
					{m.setupSkip()}
				</button>
			</div>

			<div class="flex items-center gap-3.5">
				<div class="grid w-full max-w-75 grid-cols-3 gap-1.5" aria-hidden="true">
					{#each STEPS as n (n)}
						<div
							class="h-1.5 rounded-full {n <= step
								? 'bg-indigo-600 dark:bg-indigo-400'
								: 'bg-surface-200-800'}"
						></div>
					{/each}
				</div>
				<span class="shrink-0 text-xs text-surface-600-400">
					{m.setupStep({ current: step, total: STEPS.length })}
				</span>
			</div>

			{#snippet title(text: string, intro: string)}
				<div>
					<h1
						bind:this={heading}
						tabindex="-1"
						class="mb-2 text-3xl font-bold tracking-tight outline-hidden"
					>
						{text}
					</h1>
					<p class="text-surface-600-400">{intro}</p>
				</div>
			{/snippet}

			{#if step === 1}
				{@render title(m.setupGoalTitle(), m.setupGoalIntro())}
				<div class="grid gap-3.5 sm:grid-cols-2 2xl:grid-cols-3">
					{#each goals as option (option.value)}
						<button
							type="button"
							aria-pressed={goal === option.value}
							data-testid="setup-goal-{option.value}"
							onclick={() => {
								goal = option.value;
								picked = null;
							}}
							class="flex items-start gap-3.5 rounded-xl border-2 p-4 text-left transition-colors cursor-pointer {choiceClass(
								goal === option.value
							)}"
						>
							<span
								class="flex h-10.5 w-10.5 shrink-0 items-center justify-center rounded-lg {goal ===
								option.value
									? 'bg-violet-700 text-white'
									: 'bg-surface-100-900 text-surface-600-400'}"
							>
								<i class="fa-solid {option.icon} text-lg" aria-hidden="true"></i>
							</span>
							<span class="flex flex-col gap-1">
								<span class="font-semibold">{option.label}</span>
								<span class="text-sm text-surface-600-400">{option.help}</span>
							</span>
						</button>
					{/each}
				</div>
			{:else if step === 2}
				{@render title(
					m.setupStartTitle(),
					asksOrganisation ? m.setupStartIntro() : m.setupStartIntroSingle()
				)}
				{#if asksOrganisation}
					<div class="grid gap-3 sm:grid-cols-3">
						<label class="flex flex-col gap-1.5 text-sm font-semibold">
							{m.country()}
							<select
								class="select font-normal"
								bind:value={organisation.country}
								onchange={() => (picked = null)}
								data-testid="setup-country"
							>
								<option value="">{m.setupAnyCountry()}</option>
								{#each Object.entries(countries) as [value, label] (value)}
									<option {value}>{label}</option>
								{/each}
								<option value="EU">{m.setupOtherEu()}</option>
								<option value="OTHER">{m.setupElsewhere()}</option>
							</select>
						</label>
						<label class="flex flex-col gap-1.5 text-sm font-semibold">
							{m.setupSector()}
							<select
								class="select font-normal"
								bind:value={organisation.sector}
								onchange={() => (picked = null)}
								data-testid="setup-sector"
							>
								<option value="">{m.setupAnySector()}</option>
								{#each Object.entries(sectors) as [value, label] (value)}
									<option {value}>{label}</option>
								{/each}
							</select>
						</label>
						<label class="flex flex-col gap-1.5 text-sm font-semibold">
							{m.size()}
							<select
								class="select font-normal"
								bind:value={organisation.size}
								onchange={() => (picked = null)}
								data-testid="setup-size"
							>
								<option value="">{m.setupAnySize()}</option>
								<option value="SMB">{m.setupSizeSmall()}</option>
								<option value="LARGE">{m.setupSizeLarge()}</option>
							</select>
						</label>
					</div>
				{/if}
				<p role="status" class="text-sm text-surface-600-400 empty:hidden">
					{#if !available}{m.setupNoPreset()}{:else if ranking.noMatch}{m.setupNoMatch()}{/if}
				</p>
				<div class="flex flex-col gap-3">
					{#snippet choice(
						on: boolean,
						label: string,
						description: string | null,
						length: string,
						onclick?: () => void,
						recommended = false,
						matches: string[] = []
					)}
						<button
							type="button"
							aria-pressed={on}
							{onclick}
							data-testid="setup-choice"
							class="flex items-center gap-4 rounded-xl border-2 px-4 py-3.5 text-left transition-colors cursor-pointer {choiceClass(
								on
							)}"
						>
							<span
								class="h-5 w-5 shrink-0 rounded-full bg-surface-50-950 {on
									? 'border-6 border-indigo-600 dark:border-indigo-400'
									: 'border-2 border-surface-400-600'}"
							></span>
							<span class="flex min-w-0 flex-1 flex-col gap-1">
								<span class="flex flex-wrap items-center gap-2 font-semibold">
									{label}
									{#if recommended}
										<span
											class="rounded-full bg-violet-100 px-2.5 py-0.5 text-xs text-violet-800 dark:bg-violet-900 dark:text-violet-100"
										>
											{m.recommended()}
										</span>
									{/if}
								</span>
								<span class="line-clamp-2 text-sm text-surface-600-400">{description}</span>
								{#if matches.length > 0}
									<span class="text-xs font-medium text-green-800 dark:text-green-300">
										{m.setupMatches({ criteria: matches.map((x) => matchNames[x]).join(', ') })}
									</span>
								{/if}
							</span>
							<span class="shrink-0 text-xs font-semibold text-surface-600-400">{length}</span>
						</button>
					{/snippet}
					{#if goal === 'demo'}
						{@render choice(true, m.setupDemoName(), m.setupDemoDescription(), m.setupSampleData())}
					{:else}
						{#each ranking.choices as { preset: item, matches } (item.id)}
							{@render choice(
								item.id === preset?.id,
								item.name,
								item.description,
								m.setupStepsCount({ count: item.steps_count }),
								() => {
									picked = item.id;
									error = '';
								},
								item.id === ranking.recommended,
								matches
							)}
						{/each}
					{/if}
				</div>
				<div class="space-y-2.5">
					<h2 class="font-semibold">{m.experienceQuestion()}</h2>
					<ExperiencePicker value={experience} onselect={(value) => (experience = value)} />
				</div>
			{:else}
				{@render title(m.setupReadyTitle(), m.setupReadyIntro())}
				{#if goal !== 'demo' && !isNewInstance && data.domains.length > 0}
					<label class="flex max-w-115 flex-col gap-1.5 text-sm font-semibold">
						{m.domain()}
						<select
							class="select font-normal"
							bind:value={domain}
							disabled={busy}
							data-testid="setup-domain"
						>
							<option value="">{m.setupNewDomain()}</option>
							{#each data.domains as option (option.id)}
								<option value={option.id}>{option.name}</option>
							{/each}
						</select>
					</label>
				{/if}
				{#if goal !== 'demo' && !domain}
					<label class="flex max-w-115 flex-col gap-1.5 text-sm font-semibold">
						{isNewInstance ? m.setupOrgName() : m.setupDomainName()}
						<input
							type="text"
							class="input font-normal"
							bind:value={name}
							required
							pattern=".*\S.*"
							maxlength="200"
							disabled={busy}
							data-testid="setup-name"
						/>
						<span class="text-xs font-normal text-surface-600-400">
							{isNewInstance ? m.setupOrgNameHelp() : m.setupDomainNameHelp()}
						</span>
					</label>
				{/if}
				<ul
					class="divide-y divide-surface-200-800 rounded-xl border border-surface-200-800"
					data-testid="setup-created"
				>
					{#each created as [label, help] (label)}
						<li class="flex gap-3.5 px-4 py-3.5">
							<i
								class="fa-solid fa-check mt-1 text-green-700 dark:text-green-400"
								aria-hidden="true"
							></i>
							<span class="flex flex-col gap-0.5">
								<span class="text-sm font-semibold">{label}</span>
								<span class="text-sm text-surface-600-400">{help}</span>
							</span>
						</li>
					{/each}
				</ul>
				{#if !isNewInstance && changesMenu}
					<label class="flex items-start gap-3 text-sm">
						<input
							type="checkbox"
							class="checkbox mt-0.5"
							bind:checked={adaptMenu}
							disabled={busy}
							data-testid="setup-adapt-menu"
						/>
						<span class="flex flex-col gap-0.5">
							<span class="font-semibold">{m.setupAddModules()}</span>
							<span class="text-surface-600-400">{m.setupAddModulesHelp()}</span>
						</span>
					</label>
				{/if}
			{/if}

			<div
				class="sticky bottom-0 -mx-5 mt-auto flex flex-wrap items-center justify-between gap-3 border-t border-surface-200-800 bg-surface-50-950 px-5 py-4 md:-mx-10 md:px-10 xl:-mx-16 xl:px-16"
			>
				{#if error}
					<p
						role="alert"
						class="w-full text-sm font-medium text-error-600-400"
						data-testid="setup-error"
					>
						{error}
					</p>
				{/if}
				<div>
					{#if step > 1}
						<button
							type="button"
							class="btn preset-outlined-surface-500"
							disabled={busy}
							onclick={() => goTo(step - 1)}
							data-testid="setup-back"
						>
							{m.back()}
						</button>
					{/if}
				</div>
				<div class="flex flex-wrap items-center gap-3">
					{#if busy}
						<span role="status" class="text-sm text-surface-600-400">{m.setupCreating()}</span>
					{/if}
					<button
						type="submit"
						disabled={busy || (step > 1 && !available)}
						data-testid="setup-next"
						class="btn min-w-37 bg-indigo-600 px-5 py-2.5 font-semibold text-white hover:bg-indigo-700"
					>
						{step < STEPS.length ? m.continue() : m.setupCreate()}
						<i
							class="fa-solid {busy ? 'fa-circle-notch fa-spin' : 'fa-arrow-right'} text-sm"
							aria-hidden="true"
						></i>
					</button>
				</div>
			</div>
		</form>

		<aside
			aria-labelledby="setup-menu-title"
			class="flex min-w-0 flex-[1_1_400px] flex-col gap-5 bg-linear-150 from-violet-600 to-indigo-600 px-6 py-8 text-white md:px-9 md:py-10"
		>
			<div>
				<h2 id="setup-menu-title" class="mb-1.5 text-xl font-bold">{m.setupMenuTitle()}</h2>
				<p class="text-violet-100">
					{menuNote}
				</p>
			</div>
			<div
				class="flex flex-col gap-3 rounded-xl bg-surface-50-950 p-4.5 text-surface-950-50 shadow-2xl"
				data-testid="setup-menu"
			>
				{#each menu as section (section.name)}
					<div>
						<h3 class="mb-1 text-xs font-semibold text-indigo-800 dark:text-indigo-300">
							{safeTranslate(section.name)}
						</h3>
						<ul class="flex flex-wrap gap-1.5">
							{#each section.items as item (item)}
								<li class="rounded-md bg-surface-100-900 px-2.5 py-1 text-xs">
									{safeTranslate(item)}
								</li>
							{/each}
						</ul>
					</div>
				{/each}
				<p
					class="flex items-center gap-2.5 border-t border-dashed border-surface-300-700 pt-3 text-xs text-surface-600-400"
				>
					<i class="fa-solid fa-plus text-indigo-700 dark:text-indigo-300" aria-hidden="true"></i>
					{m.setupMenuMore()}
				</p>
			</div>
		</aside>
	</div>
</div>
