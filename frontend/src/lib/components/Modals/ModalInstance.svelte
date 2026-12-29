<script lang="ts">
	import { untrack } from 'svelte';
	import { get } from 'svelte/store';
	import { getModalStore, provideModalStore, type ModalComponent } from './stores';

	interface Props {
		component: ModalComponent | undefined;
		parent: Record<string, unknown>;
	}

	let { component, parent }: Props = $props();

	// One per dialog. The dialog may still be waiting for the server when the user
	// closes it: what it calls and closes afterwards is its own, never the next one's.
	const content = untrack(() => component);
	const queue = getModalStore();
	const own = get(queue)[0];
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
