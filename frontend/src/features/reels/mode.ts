export const REEL_MODES = ['best', 'player', 'manual'] as const
export type ReelMode = (typeof REEL_MODES)[number]
