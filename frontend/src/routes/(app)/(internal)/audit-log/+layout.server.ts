import { ensureEnterpriseEdition } from '#lib/utils/access-control.js';
import type { LayoutServerLoad } from './$types';

export const load: LayoutServerLoad = () => {
	ensureEnterpriseEdition();
};
