/** Overlay and minimap load the video in pieces of this many seconds. */
export const WINDOW_S = 20
// Start loading the next window this long before playback reaches it.
// DE: Das nächste Fenster so lange vorher laden, bevor die Wiedergabe es erreicht.
export const PREFETCH_LEAD_S = 5
// A window loaded ahead must still count as fresh when playback gets there; otherwise it
// was requested again on every time update.
// DE: Ein vorgeladenes Fenster muss noch als frisch gelten, wenn die Wiedergabe ankommt;
// sonst wurde es bei jedem Zeit-Update erneut angefragt.
export const WINDOW_STALE_MS = 30_000
