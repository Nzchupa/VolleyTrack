/** Colours in the chart palette; more lines than that nobody can tell apart. */
export const MAX_PLAYERS = 8

/**
 * Players shown in the charts. The place in the list is the colour, so a player keeps the
 * colour when others are added or removed.
 * DE: Gezeigte Spieler. Der Platz in der Liste ist die Farbe; sie bleibt also, wenn andere
 * dazukommen oder wegfallen.
 */
export type Slots = readonly (string | null)[]

/** The first players, up to the number of colours. */
export function firstSlots(keys: string[]): Slots {
  return keys.slice(0, MAX_PLAYERS)
}

/** Add or remove a player; unchanged when all colours are taken. */
export function toggleSlot(slots: Slots, key: string): Slots {
  if (slots.includes(key)) {
    return slots.map((item) => (item === key ? null : item))
  }
  const free = slots.indexOf(null)
  if (free >= 0) {
    return slots.map((item, index) => (index === free ? key : item))
  }
  return slots.length < MAX_PLAYERS ? [...slots, key] : slots
}
