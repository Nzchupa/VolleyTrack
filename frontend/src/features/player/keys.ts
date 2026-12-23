/** Keys that are not meant for the player: typed into a field, held with Ctrl, or in a dialog. */
export function notForPlayer(event: KeyboardEvent): boolean {
  const { target } = event
  return (
    event.ctrlKey ||
    event.metaKey ||
    event.altKey ||
    (target instanceof HTMLElement &&
      target.closest('input:not([type=checkbox]), select, textarea') !== null) ||
    document.querySelector('[role=dialog]') !== null
  )
}
