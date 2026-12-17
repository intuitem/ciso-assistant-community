// Fallback when `enterprise/` is missing: these imports are then typed as `any`. Otherwise `paths` in
// tsconfig.json finds the real types.
declare module '#enterprise/*';
