<script lang="ts">
	import * as m from '#paraglide/messages.js';
	import { LOCALE_DISPLAY_MAP } from '#lib/utils/constants.js';
	import { fetchAllPages } from '#lib/utils/pagination.js';
	import { pptxTemplateError } from '#lib/utils/pptxTemplate.js';
	import {
		getModalStore,
		type ModalStore,
		type ModalSettings
	} from '#lib/components/Modals/stores.js';

	const modalStore: ModalStore = getModalStore();

	type TemplateFormat = 'docx' | 'typst' | 'pptx';

	interface WordTemplateVariable {
		name: string;
		type: string;
		description: string;
	}

	interface WordTemplateInfo {
		template_key: string;
		description: string;
		format: TemplateFormat;
		default_languages: string[];
		variables: WordTemplateVariable[];
		overrides: string[];
	}

	interface WordTemplateOverride {
		id: string;
		template_key: string;
		language: string;
		file: string | null;
		is_active: boolean;
	}

	const supportedLanguages = Object.keys(LOCALE_DISPLAY_MAP);

	let availableTemplates: WordTemplateInfo[] = $state([]);
	let overrides: WordTemplateOverride[] = $state([]);
	let loading = $state(true);
	let error = $state('');
	let successMessage = $state('');

	// Edit state
	let editingKey = $state('');
	let editingLang = $state('en');
	let uploading = $state(false);

	async function fetchData() {
		loading = true;
		error = '';
		try {
			const [availableRes, overridesData] = await Promise.all([
				fetch('/fe-api/custom-word-templates/available'),
				fetchAllPages<WordTemplateOverride>(fetch, '/fe-api/custom-word-templates')
			]);

			if (!availableRes.ok) {
				throw new Error('Failed to load templates');
			}
			availableTemplates = await availableRes.json();
			overrides = overridesData;
		} catch {
			error = 'Failed to load templates';
		}
		loading = false;
	}

	function getOverride(key: string, lang: string): WordTemplateOverride | undefined {
		return overrides.find((o) => o.template_key === key && o.language === lang);
	}

	function getCustomizedLanguages(key: string): string[] {
		return overrides
			.filter((o) => o.template_key === key && o.is_active && o.file)
			.map((o) => o.language);
	}

	function startEdit(key: string) {
		editingKey = key;
		editingLang = 'en';
	}

	function cancelEdit() {
		editingKey = '';
	}

	async function uploadFile(file: File) {
		uploading = true;
		successMessage = '';
		error = '';
		try {
			// Ensure override record exists
			let existing = getOverride(editingKey, editingLang);
			if (!existing) {
				const createRes = await fetch('/fe-api/custom-word-templates', {
					method: 'POST',
					headers: { 'Content-Type': 'application/json' },
					body: JSON.stringify({
						template_key: editingKey,
						language: editingLang,
						is_active: true
					})
				});
				if (!createRes.ok) {
					const errData = await createRes.json();
					error = JSON.stringify(errData);
					uploading = false;
					return;
				}
				const created = await createRes.json();
				existing = created;
				// Kept even if the file is refused, or the next try would create it again.
				overrides.push(created);
			}

			// Upload the file
			const uploadRes = await fetch(`/fe-api/custom-word-templates/${existing!.id}`, {
				method: 'POST',
				headers: {
					'Content-Disposition': `attachment; filename=${encodeURIComponent(file.name)}`
				},
				body: file
			});

			if (uploadRes.ok) {
				successMessage = m.templateSaved();
				await fetchData();
				cancelEdit();
			} else {
				const errData = await uploadRes.json();
				error = pptxTemplateError(errData) ?? errData.file ?? JSON.stringify(errData);
			}
		} catch {
			error = 'Failed to upload template';
		}
		uploading = false;
	}

	function handleFileInput(event: Event) {
		const input = event.target as HTMLInputElement;
		if (input.files?.[0]) {
			uploadFile(input.files[0]);
			// Or choosing the corrected file under the same name does nothing.
			input.value = '';
		}
	}

	function resetTemplate(key: string, lang: string) {
		const existing = getOverride(key, lang);
		if (!existing) return;

		const modal: ModalSettings = {
			type: 'confirm',
			title: m.resetToDefault(),
			body: m.confirmResetTemplate(),
			response: async (confirmed: boolean) => {
				if (!confirmed) return;
				try {
					const res = await fetch(`/fe-api/custom-word-templates/${existing.id}`, {
						method: 'DELETE'
					});
					if (!res.ok && res.status !== 204) {
						throw new Error('Failed to reset template');
					}
					successMessage = m.templateReset();
					await fetchData();
					cancelEdit();
				} catch {
					error = 'Failed to reset template';
				}
			}
		};
		modalStore.trigger(modal);
	}

	function snakeToCamel(key: string): string {
		const parts = key.split('_');
		return (
			parts[0] +
			parts
				.slice(1)
				.map((p) => p.charAt(0).toUpperCase() + p.slice(1))
				.join('')
		);
	}

	function templateName(key: string): string {
		const msgKey = `template${snakeToCamel(key).charAt(0).toUpperCase() + snakeToCamel(key).slice(1)}Name`;
		const fn = (m as Record<string, (() => string) | undefined>)[msgKey];
		return fn ? fn() : key.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
	}

	function templateDescription(key: string): string {
		const msgKey = `template${snakeToCamel(key).charAt(0).toUpperCase() + snakeToCamel(key).slice(1)}Description`;
		const fn = (m as Record<string, (() => string) | undefined>)[msgKey];
		return fn ? fn() : '';
	}

	function langLabel(code: string): string {
		return (LOCALE_DISPLAY_MAP as Record<string, string>)[code] ?? code.toUpperCase();
	}

	const FORMATS: Record<
		TemplateFormat,
		{ icon: string; accept: string; uploadHelp: () => string; syntaxHelp: () => string }
	> = {
		docx: {
			icon: 'fa-file-word',
			accept: '.docx',
			uploadHelp: m.wordTemplateUploadHelp,
			syntaxHelp: m.wordTemplateSyntaxHelp
		},
		typst: {
			icon: 'fa-file-pdf',
			accept: '.typ',
			uploadHelp: m.typstTemplateUploadHelp,
			syntaxHelp: m.typstTemplateSyntaxHelp
		},
		pptx: {
			icon: 'fa-file-powerpoint',
			accept: '.pptx',
			uploadHelp: m.pptxTemplateUploadHelp,
			syntaxHelp: m.pptxTemplateSyntaxHelp
		}
	};

	const PPTX_TAGS: [string, () => string][] = [
		['{{ variable }}', m.pptxTagValue],
		['{%slide if rows %}', m.pptxTagSlideIf],
		['{%slide for row in rows %}', m.pptxTagSlideFor],
		['{%tr for row in rows %} ... {%tr endfor %}', m.pptxTagRow],
		['{{ chart(data) }}', m.pptxTagChart],
		['{{ matrix(view) }}', m.pptxTagMatrix],
		['{{ radar(data) }}', m.pptxTagRadar],
		['{{ killchain(data) }}', m.pptxTagKillChain],
		['{{ badge(level) }}', m.pptxTagBadge]
	];

	const editingFormat = $derived(
		availableTemplates.find((t) => t.template_key === editingKey)?.format ?? 'docx'
	);

	function getTemplateVariables(key: string): WordTemplateVariable[] {
		return availableTemplates.find((t) => t.template_key === key)?.variables || [];
	}

	const TYPE_BADGE_CLASSES: Record<string, string> = {
		string: 'preset-filled-primary-500',
		number: 'preset-filled-success-500',
		object: 'preset-filled-warning-500',
		list: 'preset-filled-tertiary-500',
		image: 'preset-filled-surface-900-100'
	};

	$effect(() => {
		fetchData();
	});
</script>

<div class="flex flex-col gap-6">
	<span class="text-surface-600-400">{m.reportTemplatesDescription()}</span>
	<div class="card p-4 preset-tonal-warning w-fit">
		<i class="fa-solid fa-warning mr-2 text-warning-900-5"></i>
		{m.wordTemplatesWarning()}
	</div>

	{#if successMessage}
		<div class="alert preset-filled-success-500 p-3">
			{successMessage}
		</div>
	{/if}

	{#if error}
		<div class="alert preset-filled-error-500 p-3">
			{error}
		</div>
	{/if}

	{#if loading}
		<div class="flex justify-center p-8">
			<i class="fa-solid fa-spinner fa-spin text-2xl"></i>
		</div>
	{:else if editingKey}
		<!-- Upload panel -->
		<div class="card bg-surface-50-950 shadow-lg">
			<header class="flex items-center justify-between p-4 border-b border-surface-200-800">
				<div class="flex items-center gap-3">
					<button
						class="btn btn-sm preset-outlined-surface-500"
						type="button"
						onclick={cancelEdit}
						title={m.cancel()}
					>
						<i class="fa-solid fa-arrow-left text-xs"></i>
					</button>
					<div>
						<h3 class="h4 font-semibold">{templateName(editingKey)}</h3>
						<p class="text-sm text-surface-600-400">{templateDescription(editingKey)}</p>
					</div>
				</div>
				<div class="flex items-center gap-2">
					{#if getOverride(editingKey, editingLang)?.file}
						<span class="badge preset-filled-warning-500 text-xs">{m.customized()}</span>
					{/if}
				</div>
			</header>

			<div class="p-4 space-y-4">
				<!-- Language selector row -->
				<div class="flex items-center justify-between">
					<div class="flex items-center gap-3">
						<label class="label font-medium" for="word-template-lang">{m.language()}</label>
						<select id="word-template-lang" class="select w-48" bind:value={editingLang}>
							{#each supportedLanguages as lang}
								<option value={lang}>{langLabel(lang)}</option>
							{/each}
						</select>
					</div>
					{#if getOverride(editingKey, editingLang)?.file}
						<button
							class="btn btn-sm preset-outlined-error-500"
							type="button"
							onclick={() => resetTemplate(editingKey, editingLang)}
						>
							<i class="fa-solid fa-rotate-left text-xs"></i>
							{m.resetToDefault()}
						</button>
					{/if}
				</div>

				<hr />

				<!-- Current file info -->
				{#if getOverride(editingKey, editingLang)?.file}
					<div class="flex items-center gap-2 text-sm text-surface-600-400">
						<i class="fa-solid {FORMATS[editingFormat].icon} text-primary-500"></i>
						<span>{getOverride(editingKey, editingLang)?.file}</span>
						<a
							href="/fe-api/custom-word-templates/{getOverride(editingKey, editingLang)
								?.id}/download"
							class="btn btn-sm preset-outlined-surface-500"
							download
						>
							<i class="fa-solid fa-download text-xs"></i>
							{m.download()}
						</a>
					</div>
				{/if}

				<!-- Upload -->
				<div>
					<label class="label font-medium" for="word-file-upload">{m.uploadTemplate()}</label>
					<input
						id="word-file-upload"
						type="file"
						accept={FORMATS[editingFormat].accept}
						class="input mt-1"
						onchange={handleFileInput}
						disabled={uploading}
					/>
					<p class="text-xs text-surface-600-400 mt-1">
						{FORMATS[editingFormat].uploadHelp()}
					</p>
				</div>

				{#if uploading}
					<div class="flex items-center gap-2 text-sm">
						<i class="fa-solid fa-spinner fa-spin"></i>
						<span>{m.uploading()}</span>
					</div>
				{/if}

				<!-- Available variables reference -->
				{#if getTemplateVariables(editingKey).length > 0}
					<details class="p-3 rounded-lg bg-surface-50-950">
						<summary class="cursor-pointer font-medium text-sm">
							<i class="fa-solid fa-code text-xs mr-1"></i>
							{m.templateVariables()}
						</summary>
						<p class="text-xs text-surface-600-400 mt-2 mb-3">
							{FORMATS[editingFormat].syntaxHelp()}
						</p>
						{#if editingFormat === 'pptx'}
							<div class="text-xs text-surface-600-400 mb-3 space-y-1 font-mono">
								{#each PPTX_TAGS as [tag, meaning]}
									<p>{tag} &mdash; {meaning()}</p>
								{/each}
							</div>
						{:else if editingFormat === 'docx'}
							<div class="text-xs text-surface-600-400 mb-3 space-y-1 font-mono">
								<p>{'{{variable}}'} &mdash; simple value</p>
								<p>{'{{image}}'} &mdash; inline image</p>
								<p>
									{'{%tr for ra in requirement_assessments %} ... {%tr endfor %}'} &mdash; table rows
								</p>
							</div>
						{/if}
						<div class="space-y-2 mt-2">
							{#each getTemplateVariables(editingKey) as variable}
								<div class="flex items-start gap-2 text-sm">
									<code class="bg-surface-200-800 px-2 py-0.5 rounded text-xs font-mono shrink-0"
										>{variable.name}</code
									>
									<span
										class="badge text-xs shrink-0 {TYPE_BADGE_CLASSES[variable.type] ??
											'preset-filled-surface-900-100'}">{variable.type}</span
									>
									<span class="text-surface-600-400 text-xs">{variable.description}</span>
								</div>
							{/each}
						</div>
					</details>
				{/if}
			</div>

			<footer class="flex items-center gap-2 p-4 border-t border-surface-200-800">
				<a
					href="/fe-api/custom-word-templates/download-default/{editingKey}/{editingLang}"
					class="btn preset-outlined-surface-500"
					download
				>
					<i class="fa-solid fa-download text-xs mr-1"></i>
					{m.downloadDefaultTemplate()}
				</a>
				<div class="flex-1"></div>
				<button class="btn preset-outlined-surface-500" type="button" onclick={cancelEdit}>
					{m.cancel()}
				</button>
			</footer>
		</div>
	{:else}
		<!-- Templates list -->
		<div class="card bg-surface-50-950 shadow-lg overflow-hidden">
			{#each availableTemplates as template, i}
				{@const customLangs = getCustomizedLanguages(template.template_key)}
				{#if i > 0}
					<hr class="border-surface-200-800" />
				{/if}
				<div class="flex items-center gap-4 px-4 py-3 hover:bg-surface-100-900 transition-colors">
					<i class="fa-solid {FORMATS[template.format].icon} text-primary-500"></i>
					<div class="flex-1 min-w-0">
						<div class="flex items-center gap-2">
							<span class="font-medium">{templateName(template.template_key)}</span>
							{#if customLangs.length > 0}
								{#each customLangs as lang}
									<span class="badge preset-filled-warning-500 text-xs">
										{lang.toUpperCase()}
									</span>
								{/each}
							{/if}
						</div>
						<p class="text-sm text-surface-600-400 truncate">
							{templateDescription(template.template_key)}
						</p>
					</div>
					<button
						class="btn btn-sm preset-outlined-primary-500 shrink-0"
						type="button"
						onclick={() => startEdit(template.template_key)}
						title={m.editTemplate()}
					>
						<i class="fa-solid fa-pen text-xs"></i>
						{m.editTemplate()}
					</button>
				</div>
			{/each}
		</div>
	{/if}
</div>
