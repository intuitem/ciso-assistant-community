<script lang="ts">
	import type { Snippet } from 'svelte';
	import { m } from '#paraglide/messages.js';
	import { getLocale } from '#paraglide/runtime.js';
	import { safeTranslate } from '#lib/utils/i18n.js';
	import { isSafeExternalUrl } from '#lib/utils/external-links.js';
	import { applicableCompliance } from '#lib/utils/portalResults.js';
	import {
		controlsByTheme,
		fileLabel,
		foldedItems,
		latestFirst,
		sectionLayout,
		startsWithCertifications,
		TEXT_BLOCKS,
		tileHref
	} from '#lib/utils/trustPortal.js';
	import MarkdownRenderer from '#lib/components/MarkdownRenderer.svelte';
	import ResultBar from './ResultBar.svelte';

	let {
		sections = [],
		portalToken,
		onrequest,
		nav
	}: {
		sections: any[];
		portalToken?: string;
		onrequest?: (item: any) => void;
		nav?: Snippet;
	} = $props();

	let unfolded = $state<Record<number, boolean>>({});

	const hrefOf = (item: any) => tileHref(item, portalToken);
	const isFile = (item: any) => item.target?.dest === 'document';
	const defaultIcon = (item: any) =>
		item.kind === 'external' ? 'fa-link' : isFile(item) ? 'fa-file-lines' : 'fa-certificate';

	// Validity dates are plain days: UTC keeps them from shifting with the visitor's clock.
	const fmt = (day: string) => {
		const date = new Date(day);
		return isNaN(date.getTime())
			? day
			: date.toLocaleDateString(getLocale(), { year: 'numeric', month: 'short', timeZone: 'UTC' });
	};
	const fmtDay = (day: string) => {
		const date = new Date(day);
		return isNaN(date.getTime())
			? day
			: date.toLocaleDateString(getLocale(), { dateStyle: 'long', timeZone: 'UTC' });
	};
	// Dated as the version is in CISO Assistant: it can be older than this page.
	const versionOf = (document: any) => {
		const { version, version_date } = document ?? {};
		if (!version) return '';
		return version_date
			? m.publishedVersionDated({ version, date: fmtDay(version_date) })
			: m.publishedVersionNumber({ version });
	};
	const validity = ({ valid_from, valid_until }: any) => {
		if (valid_from && valid_until) return `${fmt(valid_from)} – ${fmt(valid_until)}`;
		if (valid_until) return `${m.validUntil()} ${fmt(valid_until)}`;
		return valid_from ? `${m.since()} ${fmt(valid_from)}` : '';
	};
	const scoreText = (snapshot: any) => {
		const { score, max_score } = snapshot?.summary ?? {};
		if (score == null || snapshot.display_mode === 'result') return '';
		return `${m.score()} ${score}${max_score ? ` / ${max_score}` : ''}`;
	};
	const complianceText = (snapshot: any) => {
		const c = snapshot?.display_mode === 'score' ? null : applicableCompliance(snapshot?.summary);
		return c
			? `${c.percent}% ${m.trustApplicableCompliance({ count: c.compliant, total: c.total })}`
			: '';
	};
	const expired = (target: any) =>
		!!target.valid_until && target.valid_until < new Date().toISOString().slice(0, 10);
</script>

{#snippet title(item: any, text: string)}
	{@const href = hrefOf(item)}
	<h3 class="font-semibold break-words">
		{#if href}
			<!-- Stretched over the card, so links inside the description stay valid HTML. -->
			<a
				{href}
				target={item.kind === 'framework' ? undefined : '_blank'}
				rel={item.kind === 'framework' ? undefined : 'noopener noreferrer'}
				class="after:absolute after:inset-0 hover:underline">{text}</a
			>
		{:else}
			{text}
		{/if}
	</h3>
{/snippet}

{#snippet details(item: any)}
	{@const target = item.target ?? {}}
	{@const meta = [
		fileLabel(item.document),
		versionOf(item.document),
		item.document?.access ? m.onRequest() : '',
		validity(target),
		item.kind === 'update' && target.date ? fmtDay(target.date) : '',
		item.kind === 'subprocessor' ? target.purpose : '',
		item.kind === 'subprocessor' ? target.location : '',
		item.kind === 'control' ? target.theme : '',
		complianceText(item.snapshot),
		scoreText(item.snapshot)
	]
		.filter(Boolean)
		.join(' · ')}
	{#if item.description}
		<div class="text-sm text-surface-600-400 [&_a]:relative [&_a]:z-10">
			<MarkdownRenderer content={item.description} />
		</div>
	{/if}
	{#if meta}
		<p class="mt-1 text-sm text-surface-600-400">{meta}</p>
	{/if}
	{#if expired(target)}
		<span
			class="mt-1 inline-block rounded-full bg-error-500/15 px-2 py-0.5 text-xs text-error-700 dark:text-error-300"
		>
			{m.expired()}
		</span>
	{/if}
{/snippet}

{#snippet requestButton(item: any)}
	{#if onrequest && item.document?.access}
		<button
			type="button"
			onclick={() => onrequest(item)}
			aria-label="{m.requestAccess()} {safeTranslate(item.title)}"
			class="inline-flex min-h-10 shrink-0 items-center gap-2 rounded-md border border-surface-300-700 px-4 text-sm font-medium hover:border-(--portal-accent)"
		>
			<i class="fa-solid fa-lock" aria-hidden="true"></i>{m.requestAccess()}
		</button>
	{/if}
{/snippet}

{#snippet badge(item: any)}
	{#if isSafeExternalUrl(item.target?.image_url)}
		<img src={item.target.image_url} alt="" class="h-12 w-12 shrink-0 object-contain" />
	{:else}
		<span
			class="grid h-12 w-12 shrink-0 place-items-center rounded-full bg-(--portal-accent) text-lg text-(--portal-on-accent)"
		>
			<i class="fa-solid {item.icon || defaultIcon(item)}" aria-hidden="true"></i>
		</span>
	{/if}
{/snippet}

{#snippet certification(item: any)}
	{@render badge(item)}
	<div class="min-w-0">
		{@render title(item, safeTranslate(item.title))}
		{@render details(item)}
		{#if onrequest && item.document?.access}
			<div class="mt-3">{@render requestButton(item)}</div>
		{/if}
	</div>
{/snippet}

{#snippet framework(item: any)}
	{@const snap = item.snapshot}
	{@const summary = snap.summary ?? {}}
	{@const mode = snap.display_mode ?? 'both'}
	{@const compliance = applicableCompliance(summary)}
	<div class="flex items-baseline justify-between gap-4">
		{@render title(item, safeTranslate(item.title) || snap.framework_name)}
		{#if mode !== 'result' && summary.score != null}
			<span class="shrink-0 text-sm text-surface-600-400">
				{m.score()}
				<b class="text-surface-900-100">{summary.score}</b>{summary.max_score
					? ` / ${summary.max_score}`
					: ''}
			</span>
		{/if}
	</div>
	{#if item.description}
		<div class="text-sm text-surface-600-400 [&_a]:relative [&_a]:z-10">
			<MarkdownRenderer content={item.description} />
		</div>
	{/if}
	{#if mode !== 'score'}
		{#if compliance}
			<p class="mt-3 mb-4">
				<span class="text-4xl font-bold tracking-tight">{compliance.percent}%</span>
				<span class="text-surface-600-400">
					{m.trustApplicableCompliance({
						count: compliance.compliant,
						total: compliance.total
					})}
				</span>
			</p>
		{/if}
		<ResultBar {summary} />
	{:else}
		<p class="mt-3 text-sm text-surface-600-400">
			{summary.requirement_count ?? 0}
			{m.requirements()}
		</p>
	{/if}
{/snippet}

<div class="space-y-12">
	{#if !startsWithCertifications(sections)}{@render nav?.()}{/if}
	{#each sections as section, i}
		{@const strip = i === 0 && startsWithCertifications(sections)}
		{@const all =
			sectionLayout(section) === 'update' ? latestFirst(section.items) : (section.items ?? [])}
		{@const folded = strip
			? all
			: sectionLayout(section) === 'control'
				? controlsByTheme(all).flatMap((t) => foldedItems(t.items))
				: foldedItems(all)}
		{@const items = unfolded[i] ? all : folded}
		<section id="section-{i}" class="scroll-mt-16">
			{#if section.title}
				<!-- The strip overlaps the banner, where a heading would be unreadable. -->
				<h2 class={strip ? 'sr-only' : 'text-2xl font-semibold tracking-tight'}>
					{section.title}
				</h2>
			{/if}
			{#if section.description && !strip}
				<p class="mt-1 text-surface-600-400">{section.description}</p>
			{/if}

			{#if strip}
				<div
					class="grid gap-px overflow-hidden rounded-xl border border-surface-200-800 bg-surface-200-800 shadow-lg {items.length ===
					1
						? ''
						: items.length % 3 === 0
							? 'md:grid-cols-3'
							: 'md:grid-cols-2'} -mt-16"
				>
					{#each items as item}
						<div class="relative flex gap-4 bg-white p-6 dark:bg-surface-900">
							{@render certification(item)}
						</div>
					{/each}
				</div>
				{#if section.description}
					<p class="mt-3 text-surface-600-400">{section.description}</p>
				{/if}
			{:else if sectionLayout(section) === 'subprocessor'}
				<div
					class="mt-5 overflow-x-auto rounded-xl border border-surface-200-800 bg-white dark:bg-surface-900"
				>
					<table class="w-full text-left text-sm sm:text-base">
						<thead>
							<tr class="border-b border-surface-200-800 text-sm text-surface-600-400">
								<th class="px-4 py-3 font-medium sm:px-6">{m.name()}</th>
								<th class="px-4 py-3 font-medium sm:px-6">{m.purpose()}</th>
								<th class="px-4 py-3 font-medium sm:px-6">{m.processingLocation()}</th>
							</tr>
						</thead>
						<tbody>
							{#each items as item}
								<tr class="align-top not-last:*:border-b *:border-surface-200-800">
									<th scope="row" class="px-4 py-4 font-semibold break-words sm:px-6">
										{#if isSafeExternalUrl(item.target?.url)}
											<a
												href={item.target.url}
												target="_blank"
												rel="noopener noreferrer"
												class="underline underline-offset-4">{item.title}</a
											>
										{:else}
											{item.title}
										{/if}
									</th>
									<td class="px-4 py-4 text-surface-600-400 sm:px-6"
										>{item.target?.purpose || '—'}</td
									>
									<td class="px-4 py-4 text-surface-600-400 sm:px-6"
										>{item.target?.location || '—'}</td
									>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
			{:else if sectionLayout(section) === 'control'}
				{@const themes = controlsByTheme(items)}
				<div class="mt-5 grid gap-5 {themes.length > 1 ? 'md:grid-cols-2' : ''}">
					{#each themes as { theme, items: controls }}
						<div
							class="min-w-0 rounded-xl border border-surface-200-800 bg-white p-6 dark:bg-surface-900"
						>
							{#if theme || themes.length > 1}
								<h3 class="mb-3 font-semibold break-words">{theme || m.other()}</h3>
							{/if}
							<ul class="list-disc space-y-2 pl-5 marker:text-(--portal-accent)">
								{#each controls as control}
									<li class="break-words">
										{control.title}
										{#if control.description}
											<div class="text-sm text-surface-600-400">
												<MarkdownRenderer content={control.description} />
											</div>
										{/if}
									</li>
								{/each}
							</ul>
						</div>
					{/each}
				</div>
			{:else if sectionLayout(section) === 'text'}
				<div class="mt-5 space-y-8">
					{#each items as item}
						<div>
							{#if item.title}<h3 class="mb-1 font-semibold break-words">{item.title}</h3>{/if}
							<div class="leading-relaxed break-words">
								<MarkdownRenderer content={item.description} />
							</div>
						</div>
					{/each}
				</div>
			{:else if sectionLayout(section) === 'question'}
				<div
					class="mt-5 divide-y divide-surface-200-800 rounded-xl border border-surface-200-800 bg-white dark:bg-surface-900"
				>
					{#each items as item}
						<details class="group">
							<summary
								class="flex cursor-pointer list-none items-center justify-between gap-4 px-4 py-4 font-semibold sm:px-6 [&::-webkit-details-marker]:hidden"
							>
								<span class="min-w-0 break-words">{item.title}</span>
								<i
									class="fa-solid fa-chevron-down shrink-0 text-sm text-surface-500 transition-transform group-open:rotate-180 motion-reduce:transition-none"
									aria-hidden="true"
								></i>
							</summary>
							<div class="max-w-prose px-4 pb-5 text-surface-600-400 sm:px-6">
								<MarkdownRenderer content={item.description} />
							</div>
						</details>
					{/each}
				</div>
			{:else if sectionLayout(section) === 'update'}
				<ol class="mt-5 space-y-8 border-l border-surface-300-700 pl-6">
					{#each items as item}
						<li class="relative">
							<span
								class="absolute top-1.5 -left-6 h-2.5 w-2.5 -translate-x-1/2 rtl:translate-x-1/2 rounded-full bg-(--portal-accent)"
								aria-hidden="true"
							></span>
							<time datetime={item.target?.date} class="text-sm text-surface-600-400"
								>{fmtDay(item.target?.date ?? '')}</time
							>
							<h3 class="font-semibold break-words">{item.title}</h3>
							{#if item.description}
								<div class="mt-1 max-w-prose text-surface-600-400">
									<MarkdownRenderer content={item.description} />
								</div>
							{/if}
						</li>
					{/each}
				</ol>
			{:else if sectionLayout(section) === 'list'}
				<ul
					class="mt-5 divide-y divide-surface-200-800 rounded-xl border border-surface-200-800 bg-white dark:bg-surface-900"
				>
					{#each items as item}
						{@const href = hrefOf(item)}
						<li
							class="flex flex-wrap items-center gap-x-4 gap-y-3 px-4 py-4 sm:flex-nowrap sm:px-6"
						>
							<i
								class="fa-solid {item.icon ||
									defaultIcon(item)} w-6 shrink-0 text-center text-xl text-surface-500"
								aria-hidden="true"
							></i>
							<div class="min-w-0 flex-1">
								{#if item.title || item.snapshot}
									<h3 class="font-semibold break-words">
										{safeTranslate(item.title) || item.snapshot?.framework_name}
									</h3>
								{/if}
								{@render details(item)}
							</div>
							{#if item.kind === 'metric'}
								<span class="text-2xl font-bold">{item.target?.value ?? '—'}</span>
							{:else if href}
								<!-- Own line on phones, so the text keeps the full width. -->
								<div class="basis-full pl-10 sm:basis-auto sm:pl-0">
									<a
										{href}
										target={item.kind === 'framework' ? undefined : '_blank'}
										rel={item.kind === 'framework' ? undefined : 'noopener noreferrer'}
										aria-label="{isFile(item) ? m.download() : m.open()} {safeTranslate(
											item.title
										)}"
										class="inline-flex min-h-10 shrink-0 items-center gap-2 rounded-md border border-surface-300-700 px-4 text-sm font-medium hover:border-(--portal-accent)"
									>
										{#if isFile(item)}
											<i class="fa-solid fa-download" aria-hidden="true"></i>{m.download()}
										{:else}
											{m.open()}
											{#if item.kind !== 'framework'}
												<i class="fa-solid fa-arrow-up-right-from-square text-xs" aria-hidden="true"
												></i>
											{/if}
										{/if}
									</a>
								</div>
							{:else if onrequest && item.document?.access}
								<div class="basis-full pl-10 sm:basis-auto sm:pl-0">
									{@render requestButton(item)}
								</div>
							{/if}
						</li>
					{/each}
				</ul>
			{:else}
				<div class="mt-5 grid gap-5 md:grid-cols-2">
					{#each items as item}
						<div
							class="relative min-w-0 rounded-xl border border-surface-200-800 bg-white p-6 dark:bg-surface-900 {hrefOf(
								item
							)
								? 'hover:border-(--portal-accent)'
								: ''}"
						>
							{#if item.kind === 'framework' && item.snapshot}
								{@render framework(item)}
							{:else if TEXT_BLOCKS.includes(item.kind)}
								{#if item.title}{@render title(item, item.title)}{/if}
								{@render details(item)}
							{:else if item.kind === 'metric'}
								<div class="text-4xl font-bold tracking-tight">{item.target?.value ?? '—'}</div>
								<div class="mt-1 text-surface-600-400">{safeTranslate(item.title)}</div>
							{:else}
								<div class="flex gap-4">{@render certification(item)}</div>
							{/if}
						</div>
					{/each}
				</div>
			{/if}
			{#if folded.length < all.length}
				<button
					type="button"
					onclick={() => (unfolded[i] = !unfolded[i])}
					aria-expanded={!!unfolded[i]}
					class="mt-4 inline-flex min-h-10 items-center gap-2 rounded-md border border-surface-300-700 px-4 text-sm font-medium hover:border-(--portal-accent)"
				>
					{unfolded[i] ? m.viewLess() : `${m.viewMore()} (${all.length - folded.length})`}
					<span class="sr-only">{section.title}</span>
				</button>
			{/if}
		</section>
		{#if strip}{@render nav?.()}{/if}
	{/each}
</div>
