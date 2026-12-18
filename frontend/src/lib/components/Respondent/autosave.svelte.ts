export interface Change {
	id: string;
	field: string;
	value: unknown;
	/** Question URN, when the field is `answers`. */
	urn?: string;
	/** Typed text stays on screen when the server refuses it. */
	keep?: boolean;
	error?: 'network' | 'refused';
}

export type Outcome = 'saved' | 'refused' | 'network';

const RETRY_DELAY = 10_000;

export const changeKey = ({ id, field, urn = '' }: Pick<Change, 'id' | 'field' | 'urn'>) =>
	`${id}:${field}:${urn}`;

/** Sends changes one at a time and keeps the unsaved ones until the server has them. */
export class Autosave {
	changes = $state<Record<string, Change>>({});
	savedAt = $state<Date | null>(null);
	unsaved = $derived(Object.keys(this.changes).length > 0);
	failed = $derived(Object.values(this.changes).filter((change) => change.error));

	#send: (id: string, patch: Record<string, unknown>) => Promise<Outcome>;
	#settled: (refused: Change[]) => void | Promise<void>;
	#running: Promise<void> | null = null;
	#timer: ReturnType<typeof setTimeout> | undefined;
	#stopped = false;

	constructor(
		send: (id: string, patch: Record<string, unknown>) => Promise<Outcome>,
		settled: (refused: Change[]) => void | Promise<void>
	) {
		this.#send = send;
		this.#settled = settled;
	}

	save(change: Change, delay = 0) {
		this.changes[changeKey(change)] = change;
		if (delay) this.#schedule(delay);
		else this.flush();
	}

	retry() {
		for (const change of this.failed) change.error = undefined;
		return this.flush();
	}

	flush(): Promise<void> {
		clearTimeout(this.#timer);
		return (this.#running ??= this.#run());
	}

	stop() {
		this.#stopped = true;
		clearTimeout(this.#timer);
	}

	#schedule(delay: number) {
		clearTimeout(this.#timer);
		this.#timer = setTimeout(() => this.flush(), delay);
	}

	#next() {
		return Object.entries(this.changes).find(([, change]) => change.error !== 'refused');
	}

	async #run() {
		await null;
		let refused: Change[] = [];
		let saved = false;
		let offline = false;
		let entry;
		while ((entry = this.#next())) {
			const [key, change] = entry;
			const { id, field, urn, value } = change;
			const outcome = await this.#send(id, { [field]: urn ? { [urn]: value } : value });
			if (outcome === 'network') {
				for (const other of Object.values(this.changes)) other.error ??= 'network';
				offline = true;
				break;
			}
			if (outcome === 'saved') {
				saved = true;
				this.savedAt = new Date();
				refused = refused.filter((old) => changeKey(old) !== key);
			}
			// Edited again while it was being sent: the newer value goes next.
			if (this.changes[key] !== change) continue;
			if (outcome === 'refused') refused.push(change);
			if (outcome === 'refused' && change.keep) change.error = 'refused';
			else delete this.changes[key];
		}
		// Awaited so that a flush also covers the reload that follows a save.
		if (saved || refused.length) await this.#settled(refused);
		this.#running = null;
		if (this.#stopped) return;
		if (offline) this.#schedule(RETRY_DELAY);
		else if (Object.values(this.changes).some((change) => !change.error)) await this.flush();
	}
}
