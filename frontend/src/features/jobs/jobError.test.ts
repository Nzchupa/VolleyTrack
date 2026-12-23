import { describe, expect, it } from 'vitest'

import i18n from '@/i18n'

import { jobErrorText } from './jobError'

describe('jobErrorText', () => {
  it('translates known codes and keeps other errors', () => {
    const t = i18n.t
    expect(jobErrorText(t, 'cloud_not_deployed: run `uv run modal deploy`')).toContain('не розгорнуто')
    expect(jobErrorText(t, 'upstream failed')).toContain('попередній крок')
    expect(jobErrorText(t, 'something new')).toBe('something new')
    expect(jobErrorText(t, null)).toBeNull()
  })

  it('names the failed step when the message is not known', () => {
    expect(jobErrorText(i18n.t, "Command '['ffprobe'…", 'proxy')).toMatch(/Файл не вдалося прочитати/)
    expect(jobErrorText(i18n.t, 'CUDA out of memory. Tried…', 'detect')).toMatch(/пам'яті відеокарти/)
  })
})
