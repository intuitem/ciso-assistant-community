import { getTextDirection } from '#paraglide/runtime.js';

export const isRtl = (): boolean => getTextDirection() === 'rtl';

const MIRRORED: Record<string, string> = { ArrowLeft: 'ArrowRight', ArrowRight: 'ArrowLeft' };

/** The key in reading order: ArrowRight means "forward" in both directions. */
export const logicalKey = (key: string): string => (isRtl() && MIRRORED[key]) || key;
