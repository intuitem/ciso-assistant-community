<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import cisoMarkup from '#lib/assets/ciso.svg?raw';
	import Logo from '#lib/components/Logo/Logo.svelte';

	interface Props {
		// Client branding (enterprise): a custom logo replaces the mascot, a custom name the tagline.
		clientName?: string;
		clientLogo?: boolean;
	}

	let { clientName = '', clientLogo = false }: Props = $props();

	// Drawn over the eyes, at the end of the first group of ciso.svg (the octopus).
	const EYELIDS = `<g class="eyelids">
		<circle cx="72.3" cy="68.8" r="16" fill="#5D4495"/><circle cx="130.7" cy="68.8" r="16" fill="#5D4495"/>
		<path d="M61,70 q11.3,9 22.6,0 M119.4,70 q11.3,9 22.6,0" stroke="#101022" stroke-width="3" stroke-linecap="round"/>
	</g>`;
	// Inlined so its shapes can be animated; the XML prolog is not valid inside HTML.
	const mascotLogo = cisoMarkup.slice(cisoMarkup.indexOf('<svg')).replace('</g>', `${EYELIDS}</g>`);
	// Background octopus, without the ground shadow that shows up as a stray ellipse.
	const watermark = `data:image/svg+xml,${encodeURIComponent(cisoMarkup.replace(/<ellipse id="Oval".*?<\/ellipse>/, ''))}`;
	let logoEl: HTMLElement | undefined = $state();

	function lookAt(event: PointerEvent) {
		if (!logoEl) return;
		const box = logoEl.getBoundingClientRect();
		// The eyes sit at 25% / 34% of the logo.
		const dx = event.clientX - (box.left + box.width * 0.25);
		const dy = event.clientY - (box.top + box.height * 0.34);
		const reach = 4 / Math.max(Math.hypot(dx, dy), 60);
		logoEl.style.setProperty('--look-x', `${dx * reach}px`);
		logoEl.style.setProperty('--look-y', `${dy * reach}px`);
	}

	let lightLogo = $state(false);

	// A mostly white logo on a transparent background would vanish on the white card.
	function checkLogo(event: Event) {
		const canvas = document.createElement('canvas');
		canvas.width = canvas.height = 64;
		const ctx = canvas.getContext('2d');
		if (!ctx) return;
		ctx.drawImage(event.target as HTMLImageElement, 0, 0, 64, 64);
		const { data } = ctx.getImageData(0, 0, 64, 64);
		let visible = 0;
		let light = 0;
		for (let i = 0; i < data.length; i += 4) {
			if (data[i + 3] < 128) continue;
			visible++;
			if (Math.min(data[i], data[i + 1], data[i + 2]) > 200) light++;
		}
		lightLogo = visible < 64 * 64 && light > visible / 2;
	}
</script>

<svelte:window onpointermove={lookAt} />

<div
	class="brand-panel relative isolate flex shrink-0 flex-col items-center justify-center overflow-hidden px-6 py-6 lg:w-1/2 lg:px-12"
>
	<div class="dot-pattern absolute inset-0 -z-10" aria-hidden="true"></div>
	{#if !clientLogo}
		<div
			class="mascot absolute -bottom-24 -left-24 -z-10 hidden size-[36rem] lg:block"
			style:background-image={`url("${watermark}")`}
			aria-hidden="true"
		></div>
	{/if}
	<!-- Logos keep their own colours, so they sit on a plain card rather than on the gradient. -->
	<div
		onloadcapture={checkLogo}
		class="{lightLogo
			? 'bg-surface-950 text-white'
			: 'bg-white text-surface-950'} max-w-full rounded-2xl p-4 shadow-xl lg:p-10 lg:text-2xl [&_img]:max-h-16 [&_img+p]:mt-2 lg:[&_img+p]:mt-6 [&_img]:w-auto lg:[&_img]:max-h-64"
	>
		{#if clientLogo}
			<Logo width={320} height={320} />
		{:else}
			<div
				bind:this={logoEl}
				class="living-logo w-32 max-w-full lg:w-100"
				role="img"
				aria-label="CISO Assistant"
				data-testid="logo-image"
			>
				<!-- eslint-disable-next-line svelte/no-at-html-tags -- static asset from the bundle -->
				{@html mascotLogo}
			</div>
			{#if clientName}
				<p class="mt-2 text-center font-semibold lg:mt-6" data-testid="client-name">{clientName}</p>
			{/if}
		{/if}
	</div>
	{#if !clientName && !clientLogo}
		<p class="mt-10 hidden max-w-md text-center text-2xl leading-relaxed text-white/85 lg:block">
			<span class="reveal">{m.yourStreamlined()}</span>
			<span class="reveal font-bold text-white [animation-delay:350ms]">{m.oneStopShop()}</span>
			<span class="reveal [animation-delay:700ms]">{m.forCybersecurityProgramManagement()}</span>
		</p>
	{/if}
</div>

<style>
	.brand-panel {
		background:
			radial-gradient(circle at 80% 15%, rgba(167, 139, 250, 0.35), transparent 50%),
			linear-gradient(135deg, #271d44 0%, #5d4495 60%, #7258a2 100%);
	}

	.dot-pattern {
		background-image: radial-gradient(circle, rgba(255, 255, 255, 0.1) 1px, transparent 1px);
		background-size: 24px 24px;
	}

	/* The octopus fills the left 52% of the logo; this size crops the wordmark out. */
	.mascot {
		background-size: 192% auto;
		background-repeat: no-repeat;
		filter: brightness(0) invert(1);
		opacity: 0.06;
	}

	.living-logo :global(svg) {
		display: block;
		width: 100%;
		height: auto;
		overflow: visible;
		pointer-events: none;
	}

	.living-logo :global(.eyelids) {
		opacity: 0;
	}

	/* No peeking while the password is typed. */
	:global(main:has(input[name='password']:focus)) .living-logo :global(.eyelids) {
		opacity: 1;
	}

	@media (prefers-reduced-motion: no-preference) {
		.living-logo :global(#Calque_1 > g) {
			animation: float 4s ease-in-out infinite;
		}

		.living-logo :global(#Oval) {
			transform-box: fill-box;
			transform-origin: center;
			animation: shadow 4s ease-in-out infinite;
		}

		/* Pupils (7-8) and their glints (10-11), by position in ciso.svg. */
		.living-logo
			:global(
				#Calque_1 > g > path:is(:nth-child(7), :nth-child(8), :nth-child(10), :nth-child(11))
			) {
			translate: var(--look-x, 0) var(--look-y, 0);
			transition: translate 150ms ease-out;
		}

		:global(main:not(:has(input[name='password']:focus))) .living-logo :global(.eyelids) {
			animation: blink 5.5s infinite;
		}

		.mascot {
			animation: drift 16s ease-in-out infinite;
		}

		.reveal {
			animation: reveal 700ms ease-out backwards;
		}
	}

	@keyframes float {
		50% {
			transform: translateY(-7px);
		}
	}

	@keyframes shadow {
		50% {
			transform: scale(0.88);
		}
	}

	@keyframes blink {
		0%,
		95%,
		98%,
		100% {
			opacity: 0;
		}
		96%,
		97% {
			opacity: 1;
		}
	}

	@keyframes drift {
		50% {
			transform: translate(20px, -24px) rotate(3deg);
		}
	}

	@keyframes reveal {
		from {
			opacity: 0;
		}
	}
</style>
