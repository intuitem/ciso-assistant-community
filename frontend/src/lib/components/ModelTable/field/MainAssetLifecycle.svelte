<script lang="ts">
	import { safeTranslate } from '#lib/utils/i18n.js';

	interface Props {
		cell: { lifecycle_stage?: { name: string } | null } | null;
		[key: string]: any;
	}

	let { cell }: Props = $props();
</script>

{cell?.lifecycle_stage ? safeTranslate(cell.lifecycle_stage.name) : '--'}
