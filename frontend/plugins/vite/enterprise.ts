import path from 'node:path';
import { loadEnv, normalizePath, type Plugin } from 'vite';

const FRONTEND_DIR = path.resolve(import.meta.dirname, '../..');
const ENTERPRISE_SRC = normalizePath(path.resolve(FRONTEND_DIR, '../enterprise/frontend/src'));
// Any file in `frontend/`: imports made by enterprise files are resolved as if it made them.
const FRONTEND_IMPORTER = path.resolve(FRONTEND_DIR, 'vite.config.ts');
const EMPTY_MODULE = '\0enterprise-empty';

/** Lets `frontend/` import code that stays in `enterprise/frontend/src` (commercial license).
 *
 * `#enterprise/foo` is `enterprise/frontend/src/foo` when `IS_ENTERPRISE=true`. Otherwise it is an
 * empty module, so a community build never reads `enterprise/`. */
export function enterprise(): Plugin {
	let isEnterprise = false;

	return {
		name: 'ciso-assistant:enterprise',
		enforce: 'pre',
		config(_, { mode }) {
			const env = loadEnv(mode, FRONTEND_DIR, 'IS_ENTERPRISE');
			// Same rule as IS_ENTERPRISE in src/env.ts
			isEnterprise = (env.IS_ENTERPRISE ?? '').toLowerCase() === 'true';
			// The dev server refuses to serve files outside `frontend/` by default
			if (isEnterprise) return { server: { fs: { allow: [ENTERPRISE_SRC] } } };
		},
		resolveId(source, importer) {
			if (source.startsWith('#enterprise/')) {
				if (!isEnterprise) return EMPTY_MODULE;
				// .js -> .ts, like `#lib/*.js` in package.json
				const target = source.replace('#enterprise', ENTERPRISE_SRC).replace(/\.js$/, '.ts');
				return this.resolve(target, importer, { skipSelf: true });
			}
			// `#lib`, `#paraglide` and npm packages are looked up from the importing file's folder, but
			// `enterprise/` has no package.json, and its node_modules link (for types) isn't in Docker.
			if (importer?.startsWith(`${ENTERPRISE_SRC}/`) && !/^[./\0]/.test(source)) {
				return this.resolve(source, FRONTEND_IMPORTER, { skipSelf: true });
			}
		},
		load(id) {
			// As a component, an empty function displays nothing
			if (id === EMPTY_MODULE) return 'export default function () {}';
		}
	};
}
