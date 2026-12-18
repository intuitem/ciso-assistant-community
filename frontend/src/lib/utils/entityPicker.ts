import EntityPickerModal from '#lib/components/Modals/EntityPickerModal.svelte';
import type { ModalComponent, ModalSettings, ModalStore } from '#lib/components/Modals/stores.js';

export interface EntityPickerSource {
	/** API resource whose `/{endpoint}/autocomplete` action backs the picker. */
	endpoint: string;
	/** Object field or dot-path used as the primary row label (default 'str'). */
	labelField?: string;
	/** Optional secondary text shown after the label (e.g. 'email', 'folder.str'). */
	secondaryField?: string;
	/** Fixed query params applied to every request (e.g. scoping filters). */
	scopeFilters?: Record<string, string>;
	/** Boolean field driving an active/inactive badge + an "include inactive" toggle. */
	activeField?: string;
}

/** One of the kinds a picker offers behind a switch, e.g. users and teams. */
export interface EntityPickerKind extends EntityPickerSource {
	/** Handed to `onConfirm` with the ids, to tell which kind they are. */
	key: string;
	/** The kind's label in the switch. */
	label: string;
	/** Font Awesome classes shown in place of a row's initials. */
	icon?: string;
}

export interface EntityPickerOptions extends Partial<EntityPickerSource> {
	title?: string;
	subtitle?: string;
	confirmLabel?: string;
	/**
	 * Several kinds listed one at a time, the first on opening, instead of the
	 * single source above (whose fields then are the defaults of each kind).
	 */
	kinds?: EntityPickerKind[];
	/**
	 * Receives the selected ids on confirm, and the key of their kind when the
	 * picker has `kinds`. Selection is scoped to the visible page; on success the
	 * picker stays open and reloads, so larger scopes are composed page by page,
	 * confirm by confirm (add-only scope filters drop confirmed items from
	 * subsequent pages). Throw to keep the selection and surface the failure.
	 */
	onConfirm: (ids: string[], kind?: string) => Promise<void> | void;
}

/**
 * Open the shared entity picker modal. Wraps the modal-store plumbing so a caller
 * only supplies the picker options.
 */
export function openEntityPicker(modalStore: ModalStore, options: EntityPickerOptions): void {
	const component: ModalComponent = {
		ref: EntityPickerModal,
		props: { ...options }
	};
	const modal: ModalSettings = {
		type: 'component',
		component,
		title: options.title
	};
	modalStore.trigger(modal);
}
