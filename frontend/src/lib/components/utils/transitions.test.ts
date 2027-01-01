import { describe, expect, it, vi } from 'vitest';

const motion = vi.hoisted(() => ({ prefersReducedMotion: { current: false } }));
vi.mock('svelte/motion', () => motion);
const direction = vi.hoisted(() => ({ rtl: false }));
vi.mock('#lib/utils/direction.js', () => ({ isRtl: () => direction.rtl }));

const { dynamicTransition, fade, fly } = await import('./transitions');

describe('reduced-motion transitions', () => {
	const node = document.createElement('div');

	it('keeps the given timing by default', () => {
		motion.prefersReducedMotion.current = false;
		expect(fly(node, { y: 10, duration: 200, delay: 50 })).toMatchObject({
			duration: 200,
			delay: 50
		});
	});

	it('drops duration and delay when the user prefers reduced motion', () => {
		motion.prefersReducedMotion.current = true;
		expect(fly(node, { y: 10, duration: 200, delay: 50 })).toMatchObject({
			duration: 0,
			delay: 0
		});
		expect(fade(node)).toMatchObject({ duration: 0 });
		expect(
			dynamicTransition(node, { transition: fade, params: { duration: 150 }, enabled: true })
		).toMatchObject({ duration: 0 });
	});
});

it('flies sideways from the other side in RTL', () => {
	motion.prefersReducedMotion.current = false;
	const start = () => fly(document.createElement('div'), { x: 300 }).css?.(0, 1);
	expect(start()).toContain('translate(300px');
	direction.rtl = true;
	expect(start()).toContain('translate(-300px');
	direction.rtl = false;
});
