import { m } from '#paraglide/messages.js';
import type { ModalStore } from '#lib/components/Modals/stores.js';

type Toast = { trigger: (s: { message: string; background: string }) => void };

// Confirm-then-submit the closest <form> of the clicked element (shared delete UX).
export const confirmDeleteForm = (modalStore: ModalStore, e: MouseEvent, name: string) => {
	const form = (e.currentTarget as HTMLElement).closest('form') as HTMLFormElement;
	modalStore.trigger({
		type: 'confirm',
		title: m.delete(),
		body: m.deleteModalMessage({ name }),
		buttonTextConfirm: m.delete(),
		response: (confirmed: boolean) => {
			if (confirmed) form.requestSubmit();
		}
	});
};
type EnhanceArgs = {
	result: { type: string; data?: { error?: unknown } };
	update: (opts?: { reset?: boolean }) => Promise<void>;
};

// Activate a tile on Enter/Space, for keyboard parity with onclick.
export const onActivateKey = (handler: () => void) => (e: KeyboardEvent) => {
	if (e.key === 'Enter' || e.key === ' ') {
		e.preventDefault();
		handler();
	}
};

export const savedToast = (toast: Toast) =>
	toast.trigger({ message: m.saved(), background: 'preset-filled-success-500' });

// The first string, however deeply nested, in a DRF error body.
const firstMessage = (value: unknown): string | undefined => {
	if (typeof value === 'string') return value || undefined;
	if (value && typeof value === 'object') {
		for (const v of Object.values(value)) {
			const found = firstMessage(v);
			if (found) return found;
		}
	}
};

// The backend error body an action passes back as `error`, as one message.
export const failureMessage = (error: unknown) => {
	try {
		return firstMessage(JSON.parse(String(error))) ?? m.error();
	} catch {
		return m.error();
	}
};

export const failedToast = (toast: Toast, error: unknown) =>
	toast.trigger({ message: failureMessage(error), background: 'preset-filled-error-500' });

// use:enhance factory: a "saved" toast when the action succeeds, the backend's reason when it fails.
export const savedToastEnhance =
	(toast: Toast, opts?: { reset?: boolean }) =>
	() =>
	async ({ result, update }: EnhanceArgs) => {
		await update({ ...opts, navigate: false });
		if (result.type === 'success') savedToast(toast);
		else if (result.type === 'failure') failedToast(toast, result.data?.error);
	};
