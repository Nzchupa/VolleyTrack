import { useState } from 'react'

const STORAGE_KEY = 'volleytrack.textSize'

/** Everything is sized in rem, so the root size scales text, buttons and spacing together. */
const SIZES = { normal: '', large: '112.5%', xlarge: '125%' } as const

export type TextSize = keyof typeof SIZES
export const TEXT_SIZES = Object.keys(SIZES) as TextSize[]

function stored(): TextSize {
  const value = window.localStorage.getItem(STORAGE_KEY)
  return TEXT_SIZES.find((size) => size === value) ?? 'normal'
}

/** Before the first paint, so that nothing jumps. */
export function applyTextSize(size: TextSize = stored()) {
  document.documentElement.style.fontSize = SIZES[size]
}

export function useTextSize(): [TextSize, (size: TextSize) => void] {
  const [size, setSize] = useState(stored)
  return [
    size,
    (next) => {
      window.localStorage.setItem(STORAGE_KEY, next)
      applyTextSize(next)
      setSize(next)
    },
  ]
}
