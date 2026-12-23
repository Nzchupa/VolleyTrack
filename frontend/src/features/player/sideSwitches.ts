import type { RallyScore } from '@/lib/api'

/**
 * Set breaks inside a video without a marked side switch, with the frame in the middle of
 * the break. Teams change halves after every set, so these were probably forgotten.
 * DE: Satzpausen im Video ohne markierten Seitenwechsel, mit dem Frame in der Pausenmitte.
 */
export function missingSwitches(
  rallies: RallyScore[],
  videoId: string,
  switches: number[],
): { setNo: number; frame: number }[] {
  const inVideo = rallies.filter((rally) => rally.video_id === videoId)
  return inVideo.flatMap((rally, index) => {
    const before = inVideo[index - 1]
    if (!before || rally.set_no == null || before.set_no === rally.set_no) {
      return []
    }
    if (switches.some((frame) => frame > before.frame_start && frame <= rally.frame_end)) {
      return []
    }
    return [{ setNo: rally.set_no, frame: Math.round((before.frame_end + rally.frame_start) / 2) }]
  })
}
