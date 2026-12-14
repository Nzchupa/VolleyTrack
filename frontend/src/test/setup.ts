import '@testing-library/jest-dom/vitest'

import { vi } from 'vitest'

// jsdom does not implement fetch; stub it so TanStack Query calls resolve to empty data.
vi.stubGlobal(
  'fetch',
  vi.fn(async () => ({ ok: true, status: 200, json: async () => [] })),
)

// jsdom does not reliably expose localStorage (opaque-origin); provide a stub.
const localStorageStore = new Map<string, string>()
Object.defineProperty(window, 'localStorage', {
  configurable: true,
  value: {
    getItem: (key: string) => localStorageStore.get(key) ?? null,
    setItem: (key: string, value: string) => void localStorageStore.set(key, String(value)),
    removeItem: (key: string) => void localStorageStore.delete(key),
    clear: () => void localStorageStore.clear(),
    key: (index: number) => Array.from(localStorageStore.keys())[index] ?? null,
    get length() {
      return localStorageStore.size
    },
  },
})

// jsdom does not implement window.matchMedia; ThemeProvider relies on it.
Object.defineProperty(window, 'matchMedia', {
  writable: true,
  configurable: true,
  value: (query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  }),
})
