import { describe, expect, it } from 'vitest'

import type { TrackEdit } from '@/lib/api'

import { journal } from './journal'

const edit = (id: string, op: TrackEdit['op'], payload: Record<string, unknown>) => ({
  id,
  op,
  payload,
})

describe('journal', () => {
  it('shows one number for a slot as one action, newest first', () => {
    const entries = journal([
      edit('1', 'assign', { track_no: 4, number: 7, team_id: 'a', batch: 'x' }),
      edit('2', 'assign', { track_no: 9, number: 7, team_id: 'a', batch: 'x' }),
      edit('3', 'split', { track_no: 4, frame_idx: 50 }),
    ])
    expect(entries.map((entry) => entry.op)).toEqual(['split', 'assign'])
    expect(entries[0]).toMatchObject({ trackNos: [4], frame: 50 })
    expect(entries[1]).toMatchObject({ id: '1', trackNos: [4, 9], number: 7 })
  })
})
