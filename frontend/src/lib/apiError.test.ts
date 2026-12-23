import { describe, expect, it } from 'vitest'

import { apiError } from './apiError'

describe('apiError', () => {
  it('translates known answers of the API', () => {
    const error = apiError(409, '{"detail":"player number already exists"}')
    expect(error.status).toBe(409)
    expect(error.message).toBe('Гравець із таким номером уже є в команді.')
  })

  it('keeps an unknown detail but never shows raw JSON', () => {
    expect(apiError(409, '{"detail":"something new"}').message).toBe(
      'Не вдалося виконати дію (something new)',
    )
    expect(apiError(422, '{"detail":[{"loc":["body"],"msg":"x"}]}').message).toBe(
      'Дані заповнено неправильно',
    )
  })

  it('says when the app does not answer', () => {
    expect(apiError(0).message).toMatch(/Немає зв'язку/)
    expect(apiError(500, '').message).toMatch(/500/)
  })
})
