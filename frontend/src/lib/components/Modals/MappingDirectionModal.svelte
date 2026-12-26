<script lang="ts">
	import ChoiceCardsModal from './ChoiceCardsModal.svelte';
	import { m } from '#paraglide/messages.js';

	interface Props {
		parent: any;
		/** Opens the "map to a framework" flow (create a new audit). */
		mapTo: () => void;
		/** Opens the "map from an audit" flow (update this audit). */
		mapFrom: () => void;
		/** `true` if the user can edit(has the `"change_complianceassessment"` perm on) the source compliance assessment, `false` otherwise. */
		canEditRequirementAssessment: boolean;
		/** `true` if the user create a new compliance assessment (if he has the `"add_complianceassessment"` perm on any folder). */
		canAddComplianceAssessment: boolean;
	}

	let { parent, mapTo, mapFrom, canEditRequirementAssessment, canAddComplianceAssessment }: Props =
		$props();

	const choices = $derived(
		[
			{
				displayChoice: canEditRequirementAssessment,
				icon: 'fa-diagram-project',
				iconClass: 'text-emerald-500',
				label: m.mapToFramework(),
				description: m.mapToFrameworkDescription(),
				testId: 'map-to-framework-card',
				action: mapTo
			},
			{
				displayChoice: canAddComplianceAssessment,
				icon: 'fa-arrow-right-to-bracket',
				iconClass: 'text-indigo-500',
				label: m.mapFromAudit(),
				description: m.mapFromAuditDescription(),
				testId: 'map-from-audit-card',
				action: mapFrom
			}
		].filter(({ displayChoice }) => displayChoice)
	);
</script>

<ChoiceCardsModal {parent} title={m.applyMapping()} {choices} />
