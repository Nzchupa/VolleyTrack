import { describe, expect, it } from 'vitest'

import i18n from '@/i18n'

import { jobErrorText } from './jobError'

describe('jobErrorText', () => {
  it('translates known codes and keeps other errors', () => {
    const t = i18n.t
    expect(jobErrorText(t, 'cloud_not_deployed: run `uv run modal deploy`')).toContain('не розгорнуто')
    expect(jobErrorText(t, 'upstream failed')).toContain('попередній крок')
    expect(jobErrorText(t, 'CUDA out of memory. Tried: 2 GB')).toBe('CUDA out of memory. Tried: 2 GB')
    expect(jobErrorText(t, null)).toBeNull()
  })
})
