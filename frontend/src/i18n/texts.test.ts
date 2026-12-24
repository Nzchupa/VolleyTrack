import { describe, expect, it } from 'vitest'

import uk from './uk.json'
import raw from './uk.json?raw'

const sources = import.meta.glob<string>(['../**/*.{ts,tsx}', '!../**/*.test.{ts,tsx}'], {
  query: '?raw',
  import: 'default',
  eager: true,
})

function flat(node: object, prefix = ''): string[] {
  return Object.entries(node).flatMap(([key, value]) =>
    typeof value === 'object' && value !== null
      ? flat(value, `${prefix}${key}.`)
      : [`${prefix}${key}`],
  )
}

describe('uk.json', () => {
  // Merging two branches can leave the same group twice; the parser then silently drops one.
  // DE: Beim Zusammenführen kann eine Gruppe doppelt entstehen; der Parser verwirft dann eine.
  it('has no key twice', () => {
    // Numeric keys change their place when parsed, the length stays.
    // DE: Zahlenschlüssel wechseln beim Parsen den Platz, die Länge bleibt.
    expect(raw.trim().length).toBe(JSON.stringify(uk, null, 2).length)
  })

  it('has a text for every key the code names', () => {
    const keys = flat(uk).map((key) => key.replace(/_(one|few|many|other)$/, ''))
    // Whole groups are read too, as lists (DE: auch ganze Gruppen werden gelesen).
    const known = new Set([...keys, 'help.sections', 'help.keys', 'pages.events.how'])
    const missing = Object.entries(sources).flatMap(([file, code]) =>
      [...code.matchAll(/\bt\(\s*'([\w.]+)'/g)]
        .map(([, key]) => key)
        .filter((key) => !known.has(key))
        .map((key) => `${file}: ${key}`),
    )
    expect(missing).toEqual([])
  })
})
