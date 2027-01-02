import { hasPermissionAnywhere, isAccessAllowed } from '#lib/utils/access-control.js';
import { URL_MODEL_MAP } from '#lib/utils/crud.js';
import type { User } from '#lib/utils/types.js';

export interface NavItem {
	name?: string;
	href?: string;
	fa_icon?: string;
	adminOnly?: boolean;
	exclude?: string[];
	permissions?: string[];
	/** Like `permissions`, but held on the root folder (Global). */
	globalPermissions?: string[];
}

/** Reference lists that someone new to the field can do without at first. */
export const ADVANCED_ENTRIES = [
	'teams',
	'userGroups',
	'threats',
	'referenceControls',
	'requirementMappingSets',
	'riskMatrices',
	'documentTemplates',
	'lbListLibraryBuilder',
	'labels',
	'terminologies',
	'objectClassifications',
	'assetClasses'
];

/**
 * Permission visibility of a sidebar entry, shared by the sidebar and the command palette so
 * the two cannot offer different pages. Feature flags are a separate axis
 * (`getSidebarVisibleItems`).
 */
export function canSeeNavItem(item: NavItem, user: User | null | undefined): boolean {
	if (item.adminOnly) return Boolean(user?.is_admin);
	// Note the existing semantics: true when the user holds any non-excluded role, not when
	// they hold none of the excluded ones.
	if (item.exclude) {
		return user?.roles?.some((role: string) => !item.exclude!.includes(role)) ?? false;
	}
	if (item.globalPermissions) {
		const root = user?.root_folder_id;
		return Boolean(root) && item.globalPermissions.some((p) => isAccessAllowed(user, p, root!));
	}
	if (item.permissions) {
		return item.permissions.some((permission) => hasPermissionAnywhere(user, permission));
	}
	// An entry may preselect a filter (`/campaigns?kind=internal`); the model it maps to is
	// the path alone.
	const urlModel = item.href?.split('?')[0].split('/')[1] ?? '';
	if (Object.hasOwn(URL_MODEL_MAP, urlModel)) {
		return hasPermissionAnywhere(user, `view_${URL_MODEL_MAP[urlModel].name}`);
	}
	return false;
}
