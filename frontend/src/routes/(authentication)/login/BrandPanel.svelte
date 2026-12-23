<script lang="ts">
	import { m } from '#paraglide/messages.js';
	import ciso from '#lib/assets/ciso.svg';
</script>

<div
	class="hidden lg:flex relative lg:w-1/2 flex-col items-center justify-center overflow-hidden brand-panel"
>
	<!-- Dot pattern overlay -->
	<div class="absolute inset-0 dot-pattern" aria-hidden="true"></div>

	<!-- Owl watermark -->
	<div class="absolute inset-0 flex items-center justify-center" aria-hidden="true">
		<img
			src={ciso}
			alt=""
			class="w-80 h-80 opacity-[0.07] select-none pointer-events-none"
			draggable="false"
		/>
	</div>

	<!-- Content -->
	<div class="relative z-10 flex flex-col items-center px-12 text-center">
		<img src={ciso} alt="CISO Assistant" class="w-48 mb-8 brightness-0 invert" draggable="false" />
		<p class="text-xl font-medium text-white/80 max-w-sm leading-relaxed">
			{m.complianceRiskCommandCenter()}
		</p>
	</div>
</div>

<!-- Mobile header -->
<div class="lg:hidden flex items-center justify-center py-5 brand-panel">
	<img src={ciso} alt="CISO Assistant" class="h-10 brightness-0 invert" draggable="false" />
</div>

<style>
	.brand-panel {
		background: linear-gradient(135deg, #271d44 0%, #5d4495 60%, #7258a2 100%);
	}

	.dot-pattern {
		background-image: radial-gradient(circle, rgba(255, 255, 255, 0.06) 1px, transparent 1px);
		background-size: 24px 24px;
	}
</style>
