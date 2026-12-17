<script lang="ts">
	// Community stub. Documents on request are an enterprise feature; enterprise/frontend
	// overlays this file with the form.
	interface Props {
		access: { terms: string; terms_version: string };
		files: any[];
		portalToken?: string;
		onclose?: () => void;
	}

	let { access, files, portalToken, onclose }: Props = $props();
	void access;
	void files;
	void portalToken;
	void onclose;

	export function open(_item?: any) {}
</script>
