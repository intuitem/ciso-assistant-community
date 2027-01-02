<script lang="ts">
	import { onMount } from 'svelte';
	import { refreshAll } from '$app/navigation';
	import { page } from '$app/state';
	import { m } from '#paraglide/messages.js';
	import {
		DOCS_URL,
		getPageHelp,
		helpText,
		startTour,
		type Experience
	} from '#lib/utils/page-help.js';
	import { canPerformAction } from '#lib/utils/access-control.js';
	import { fullScreen, pageHelpOpen } from '#lib/utils/stores.js';
	import ExperiencePicker from './ExperiencePicker.svelte';

	const NEW_USER_DAYS = 30;

	const user = $derived(page.data.user);
	const help = $derived(getPageHelp(page.url.pathname));
	const experience = $derived(user?.preferences?.ui?.experience);

	const canStart = $derived(
		!help?.addModel ||
			canPerformAction({
				user,
				action: 'add',
				model: help.addModel,
				domain: user?.root_folder_id
			})
	);

	// What was closed is only known in the browser: render after mount, or the panel blinks.
	let mounted = $state(false);
	onMount(() => (mounted = true));

	const showPanel = $derived(
		help && experience !== 'expert' && ($pageHelpOpen[help.key] ?? experience === 'new')
	);
	// Administrators answer it in the setup wizard.
	const askExperience = $derived(
		user &&
			!experience &&
			!user.is_admin &&
			Date.now() - Date.parse(user.date_joined) < NEW_USER_DAYS * 24 * 3600 * 1000
	);

	let saving = $state(false);
	let failed = $state(false);

	async function saveExperience(value: Experience) {
		saving = true;
		const response = await fetch('/fe-api/user-preferences', {
			method: 'PATCH',
			body: JSON.stringify({ ui: { experience: value } })
		}).catch(() => null);
		failed = !response?.ok;
		if (!failed) await refreshAll();
		saving = false;
	}
</script>

{#if mounted && !$fullScreen}
	{#if askExperience}
		<section
			class="card mb-4 space-y-3 border border-surface-200-800 bg-surface-50-950 p-4 shadow-sm print:hidden"
			aria-labelledby="experience-question"
			data-testid="experience-card"
		>
			<h2 id="experience-question" class="text-sm font-semibold">{m.experienceQuestion()}</h2>
			<ExperiencePicker disabled={saving} onselect={saveExperience} />
			{#if failed}
				<p role="alert" class="text-sm text-error-600-400">{m.setupFailed()}</p>
			{/if}
		</section>
	{/if}
	{#if help && showPanel}
		<section
			class="card relative mb-4 border border-violet-200 bg-surface-50-950 p-4 pr-14 shadow-sm dark:border-violet-900 print:hidden"
			aria-label={m.aboutThisPage()}
			data-testid="page-help-panel"
		>
			<button
				type="button"
				class="absolute right-2 top-2 inline-flex h-9 w-9 items-center justify-center rounded-lg text-surface-600-400 hover:bg-surface-200-800 cursor-pointer"
				aria-label={m.close()}
				data-testid="page-help-close"
				onclick={() => ($pageHelpOpen = { ...$pageHelpOpen, [help.key]: false })}
			>
				<i class="fa-solid fa-xmark" aria-hidden="true"></i>
			</button>
			<dl class="grid gap-x-8 gap-y-3 text-sm lg:grid-cols-3">
				<div>
					<dt class="font-semibold text-violet-700 dark:text-violet-300">{m.pageHelpWhat()}</dt>
					<dd class="mt-1 text-surface-700-300">{helpText(help, 'What')}</dd>
				</div>
				<div>
					<dt class="font-semibold text-violet-700 dark:text-violet-300">{m.pageHelpWhen()}</dt>
					<dd class="mt-1 text-surface-700-300">{helpText(help, 'When')}</dd>
				</div>
				<div>
					<dt class="font-semibold text-violet-700 dark:text-violet-300">{m.pageHelpFirst()}</dt>
					<dd class="mt-1 text-surface-700-300">
						{helpText(help, canStart ? 'First' : 'FirstReader')}
					</dd>
				</div>
			</dl>
			<div class="mt-3 flex flex-wrap gap-x-5 gap-y-2 text-sm font-medium">
				{#if help.tour}
					<button
						type="button"
						class="text-primary-700-300 hover:underline cursor-pointer"
						data-testid="page-tour-button"
						onclick={() => startTour(help)}
					>
						<i class="fa-solid fa-wand-magic-sparkles mr-1" aria-hidden="true"></i>
						{m.showMeAround()}
					</button>
				{/if}
				<a
					href="{DOCS_URL}{help.docs}"
					target="_blank"
					rel="noopener noreferrer"
					class="text-primary-700-300 hover:underline"
				>
					<i class="fa-solid fa-book-open mr-1" aria-hidden="true"></i>
					{m.readMore()}
				</a>
			</div>
		</section>
	{/if}
{/if}
