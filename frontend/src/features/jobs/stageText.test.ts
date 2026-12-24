import { describe, expect, it } from 'vitest'

import i18n from '@/i18n'

import { stageText } from './stageText'

describe('stageText', () => {
  it.each([
    ['detecting 100/2000', 'Шукає гравців: кадр 100 з 2000'],
    ['cloud ball 5/20', 'Хмара. Шукає м’яч: кадр 5 з 20'],
    ['transcoding 40%', 'Готує копію для перегляду'],
    ['1500 frames, 20 resumed @ 369.1 fps, 17922 boxes, far half 515x213 px', '1500 кадрів, 369 кадрів/с'],
    ['ball in 779/1500 frames (52%) @ 510.0 fps', 'М’яч видно в 52 % кадрів'],
    ['14 tracks, 3/3 edits kept', 'Знайдено шматків руху: 14'],
    ['something new', 'something new'],
    [null, ''],
  ])('%s', (stage, text) => {
    expect(stageText(i18n.t, stage)).toBe(text)
  })
})
