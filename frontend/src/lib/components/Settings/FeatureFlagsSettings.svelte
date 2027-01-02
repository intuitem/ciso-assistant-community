<script lang="ts">
	import ModelForm from '#lib/components/Forms/ModelForm.svelte';
	import { FeatureFlagsSchema } from '#lib/utils/schemas.js';
	import { m } from '#paraglide/messages.js';

	let { data } = $props();
</script>

<div>
	<p class="text-surface-600-400">{m.configureFeatureFlags()}</p>
	<p class="mb-6">
		<strong>{m.featureFlagsScope()}</strong>
		<a class="anchor" href="/my-profile/settings?tab=modules">{m.changeOnlyMyMenu()}</a>
	</p>
	<ModelForm
		form={data.featureFlagForm}
		schema={FeatureFlagsSchema}
		model={data.featureFlagModel}
		cancelButton={false}
		action="/settings?/featureFlags"
	/>
</div>
