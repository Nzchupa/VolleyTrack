import type { TFunction } from 'i18next'

/**
 * The worker's English stage text as a Ukrainian sentence; unknown texts stay as they are.
 * DE: Englischer Schritttext des Workers als ukrainischer Satz; Unbekanntes bleibt.
 */
export function stageText(t: TFunction, stage: string | null): string {
  if (!stage) return ''
  const cloud = /^cloud:? /.test(stage)
  const text = stage.replace(/^cloud:? /, '')
  const known = (name: string) =>
    t(`job.stage.${name.trim().replace(/[^a-z0-9]+/gi, '_')}`, { defaultValue: '' })
  const where = (sentence: string) => (cloud ? t('job.stage.inCloud', { text: sentence }) : sentence)

  const counted = /^(.+?) (\d+)\/(\d+)$/.exec(text)
  if (counted && known(counted[1])) {
    return where(
      t('job.stage.frames', { name: known(counted[1]), done: counted[2], total: counted[3] }),
    )
  }
  const percent = /^(.+?) \d+%$/.exec(text)
  if (percent && known(percent[1])) return where(known(percent[1]))

  // Results of finished steps.
  // DE: Ergebnisse fertiger Schritte.
  const detected = /(\d+) frames.*@ ([\d.]+) fps, \d+ boxes/.exec(text)
  if (detected) {
    return t('job.stage.detected', { frames: detected[1], fps: Math.round(Number(detected[2])) })
  }
  const ball = /ball in \d+\/\d+ frames \((\d+)%\)/.exec(text)
  if (ball) return t('job.stage.ballSeen', { percent: ball[1] })
  const tracks = /^(\d+) tracks/.exec(text)
  if (tracks) return t('job.stage.tracks', { count: Number(tracks[1]) })
  const players = /^(\d+) players found$/.exec(text)
  if (players) return t('job.stage.playersFound', { count: Number(players[1]) })
  if (text.startsWith('skipped')) return t('job.stage.skipped')

  return known(text) ? where(known(text)) : stage
}
