import { useEffect, useRef } from 'react'

import { useNavigate } from 'react-router-dom'

/**
 * Asks before unsaved work is left: on closing the tab (the browser's own question) and on
 * every link inside the app, also on buttons marked `data-leaves`. The browser's back button is
 * not covered, the router in use offers no way to hold it.
 * DE: Fragt, bevor Ungespeichertes verloren geht: beim Schließen des Tabs und bei jedem Link
 * in der App, auch bei Knöpfen mit `data-leaves`. Der Zurück-Knopf des Browsers ist nicht
 * abgedeckt, der Router kann ihn nicht anhalten.
 */
export function useLeaveGuard(dirty: boolean, mayLeave: () => Promise<boolean>) {
  const navigate = useNavigate()
  const ask = useRef(mayLeave)
  ask.current = mayLeave

  useEffect(() => {
    if (!dirty) {
      return
    }
    const onUnload = (event: BeforeUnloadEvent) => event.preventDefault()
    let agreed = false
    const onClick = (event: MouseEvent) => {
      const button = (event.target as Element | null)?.closest?.<HTMLElement>('[data-leaves]')
      if (button) {
        if (!agreed) {
          event.preventDefault()
          event.stopPropagation()
          void ask.current().then((yes) => {
            agreed = yes
            if (yes) button.click()
            agreed = false
          })
        }
        return
      }
      const link = (event.target as Element | null)?.closest?.('a[href]')
      const newTab = event.ctrlKey || event.metaKey || event.shiftKey || event.button !== 0
      if (!(link instanceof HTMLAnchorElement) || newTab || link.target || link.download) {
        return
      }
      if (link.origin !== window.location.origin) {
        return
      }
      event.preventDefault()
      event.stopPropagation()
      const to = link.pathname + link.search
      void ask.current().then((yes) => yes && navigate(to))
    }
    window.addEventListener('beforeunload', onUnload)
    document.addEventListener('click', onClick, true)
    return () => {
      window.removeEventListener('beforeunload', onUnload)
      document.removeEventListener('click', onClick, true)
    }
  }, [dirty, navigate])
}
