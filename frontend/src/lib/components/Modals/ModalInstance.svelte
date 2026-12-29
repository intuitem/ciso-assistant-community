<script lang="ts">
	import { untrack } from 'svelte';
	import { get } from 'svelte/store';
	import { getModalStore, provideModalStore, type ModalComponent } from './stores';

	interface Props {
		components: Record<string, ModalComponent>;
		parent: Record<string, unknown>;
	}

	let { components, parent }: Props = $props();

	// One per dialog. The dialog may still be waiting for the server when the user
	// closes it: what it calls and closes afterwards is its own, never the next one's.
	const queue = getModalStore();
	const own = get(queue)[0];
	const content = untrack(() =>
		typeof own.component === 'string' ? components[own.component] : own.component
	);
	const isShown = () => get(queue)[0] === own;

	const answer = (value: boolean) => () => {
		if (!isShown()) return;
		own.response?.(value);
		queue.close();
	};
	const onClose = answer(false);
	const onConfirm = answer(true);

	provideModalStore({
		...queue,
		close: () => {
			if (isShown()) queue.close();
		}
	});

	const Dialog = content?.ref;
</script>

{#if content?.slot}
	<Dialog {...content.props} parent={{ ...parent, onClose, onConfirm }}>
		{content.slot}
	</Dialog>
{:else}
	<Dialog {...content?.props} parent={{ ...parent, onClose, onConfirm }} />
{/if}
