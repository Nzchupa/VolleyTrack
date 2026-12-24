import { useState } from 'react'

/** A yes/no choice about the screen, kept in the browser. */
export function useStoredFlag(key: string, initial: boolean): [boolean, (value: boolean) => void] {
  const [value, setValue] = useState(() => {
    const stored = window.localStorage.getItem(key)
    return stored === null ? initial : stored === 'true'
  })
  return [
    value,
    (next) => {
      setValue(next)
      window.localStorage.setItem(key, String(next))
    },
  ]
}
