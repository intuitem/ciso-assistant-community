<script lang="ts">
	import Article from '#lib/components/DataViz/Article.svelte';
	import { pageTitle } from '#lib/utils/stores.js';
	import { m } from '#paraglide/messages.js';
	import { IS_ENTERPRISE } from '#lib/utils/constants.js';

	export interface ExperimentalEntry {
		title: string;
		desc: string;
		link: string;
		tags: string[];
	}

	/** Enterprise-only experiments; their routes 404 in a community build. */
	export const enterpriseEditionExperimentals: ExperimentalEntry[] = IS_ENTERPRISE
		? [
				{
					title: 'Domain Whiteboard',
					desc: 'Restructure your domain hierarchy on a canvas. Drag a domain onto another — or just where its sub-domains sit — to nest it, create sub-domains in place, rename inline. Every move is confirmed with its access impact spelled out.',
					link: '/experimental/domain-board',
					tags: ['domains', 'iam', 'graph', 'canvas', 'prototype']
				}
			]
		: [];


	$pageTitle = 'Experimental';
</script>

<div class="bg-surface-50-950 grid grid-cols-2 p-4 gap-4 card">
	<Article
		title={m.requirementsExplorer()}
		desc={m.visualizeRequirements()}
		link="/requirement-assessments"
		tags={['analysis', 'audit']}
	/>
	<Article
		title="Batch Creation"
		desc="Create multiple assets, entities, or feared events at once from a simple text list"
		link="/experimental/batch-create"
		tags={['assets', 'entities', 'ebios-rm', 'bulk']}
	/>
	<Article
		title="Bulk evidence upload"
		desc="Upload multiple files or a whole directory as evidences, with conflict-resolution strategies (skip, add revision, replace, rename) and SHA-256 duplicate detection."
		link="/experimental/evidence-bulk-upload"
		tags={['evidences', 'bulk', 'upload']}
	/>
	<Article
		title="Data import"
		desc="Drop any spreadsheet: header rows, target objects, column and value mappings are suggested per tab, then reviewed. Dry run before import."
		link="/experimental/data-import"
		tags={['import', 'xlsx', 'mapping', 'prototype']}
	/>
	<Article
		title="Questionnaire Autopilot"
		desc="Upload a customer security questionnaire (.xlsx), scope it to a folder, then map its columns. LLM prefill comes next."
		link="/experimental/questionnaire-autopilot"
		tags={['agentic', 'questionnaire', 'vendor-due-diligence']}
	/>
	<Article
		title="Asset Whiteboard"
		desc="Place and link assets on a freeform canvas, per domain. Drawn edges update parent_assets in real time; positions saved in your browser."
		link="/experimental/asset-board"
		tags={['assets', 'graph', 'canvas', 'prototype']}
	/>
	<Article
		title="Asset Dependency Map"
		desc="Focus on one asset and see everything it depends on and everything depending on it, across domains. Link, unlink and create assets in place."
		link="/experimental/asset-map"
		tags={['assets', 'graph', 'dependencies', 'prototype']}
	/>
	<Article
		title="Analytics Export"
		desc="Export all analytics dashboard data as a multi-sheet Excel file (Summary, Risk Levels, Compliance, Controls, Incidents) — ready to use in Power BI or any reporting tool."
		link="/experimental/analytics-export"
		tags={['analytics', 'export', 'xlsx', 'reporting']}
	/>
	<Article
		title="Control reliance"
		desc="See which applied controls your audits, risk scenarios, and findings rely on. Compare individual controls or group them by reference control."
		link="/experimental/control-reliance"
		tags={['controls', 'analytics', 'prototype']}
	/>
	<Article
		title="Domain compliance tree"
		desc="One framework tracked across the domain tree: each domain shows its own audit and its branch average, filterable by implementation group and section. Pick a framework, or explore with generated data."
		link="/experimental/domain-tree"
		tags={['PRO', 'audit', 'domains', 'analytics', 'prototype']}
	/>
	<Article
		title={m.prereadTitle()}
		desc={m.prereadDescription()}
		link="/experimental/auditor-preread"
		tags={['audit', 'iso27001', 'certification', 'prototype']}
	/>
	{#each enterpriseEditionExperimentals as extra (extra.link)}
		<Article title={extra.title} desc={extra.desc} link={extra.link} tags={extra.tags} />
	{/each}
	<!-- <Article -->
	<!-- 	title="Multi-file evidence (UX prototype)" -->
	<!-- 	desc="Imagine an evidence whose revisions hold multiple files at once. History timeline with file-level diff (added / removed / replaced / unchanged) and arbitrary revision compare. Static fake data, no backend." -->
	<!-- 	link="/experimental/evidence-multifile" -->
	<!-- 	tags={['evidences', 'history', 'ux', 'prototype']} -->
	<!-- /> -->
</div>
