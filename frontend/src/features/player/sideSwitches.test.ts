import { expect, it } from 'vitest'

import type { RallyScore } from '@/lib/api'

import { missingSwitches } from './sideSwitches'

const rally = (video_id: string, set_no: number, frame_start: number) =>
  ({ video_id, set_no, frame_start, frame_end: frame_start + 100 }) as RallyScore

it('suggests a side switch in the middle of an unmarked set break', () => {
  const rallies = [rally('v1', 1, 0), rally('v1', 1, 200), rally('v1', 2, 900), rally('v2', 3, 0)]
  expect(missingSwitches(rallies, 'v1', [])).toEqual([{ setNo: 2, frame: 600 }])
  expect(missingSwitches(rallies, 'v1', [450])).toEqual([])
  // Set 3 starts with its own file: there is no break inside it.
  expect(missingSwitches(rallies, 'v2', [])).toEqual([])
})
