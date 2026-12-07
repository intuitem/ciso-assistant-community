import { hasPermissionAnywhere, isAccessAllowed } from '#lib/utils/access-control.js';
import { URL_MODEL_MAP } from '#lib/utils/crud.js';
import { IS_ENTERPRISE } from '#lib/utils/constants.js';
import type { NavbarItem } from './navData';
import type { User } from '#lib/utils/types.js';

/**
 * Permission visibility of a sidebar entry, shared by the sidebar and the command palette so
 * the two cannot offer different pages. Feature flags are a separate axis
 * (`getSidebarVisibleItems`).
 */
export function canSeeNavItem(item: NavbarItem, user: User | null | undefined): boolean {
	if (item.isEnterprise && !IS_ENTERPRISE) {
		// Hide enterprise-only navbar items from the community edition.
		return false;
	}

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
