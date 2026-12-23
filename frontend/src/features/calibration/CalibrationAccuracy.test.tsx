import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import '@/i18n'
import type { CalibrationQuality } from '@/lib/api'
import { projectPoint } from '@/lib/court'
import { CalibrationAccuracy } from './CalibrationAccuracy'

const NAMES = ['corner_tl', 'corner_tr', 'corner_bl', 'corner_br', 'attack_bl', 'center_r']

function quality(count: number, error_cm: number | null, unused?: string): CalibrationQuality {
  return {
    homography: [],
    lens: null,
    reprojection_error_px: 1,
    error_cm,
    point_errors: Object.fromEntries(
      NAMES.slice(0, count).map((name, i) => [name, { error_cm: i, used: name !== unused }]),
    ),
  }
}

describe('CalibrationAccuracy', () => {
  it('says that 4 points cannot be checked instead of showing zero', () => {
    render(<CalibrationAccuracy quality={quality(4, null)} />)
    expect(screen.getByText(/З 4 точками перевірити точність неможливо/)).toBeInTheDocument()
    expect(screen.queryByText(/±/)).not.toBeInTheDocument()
  })

  it('shows centimetres and asks for more points below 6', () => {
    render(<CalibrationAccuracy quality={quality(5, 12.4)} />)
    expect(screen.getByText(/±12 см/)).toBeInTheDocument()
    expect(screen.getByText(/Від 6 точок/)).toBeInTheDocument()
  })

  it('names a misplaced point', () => {
    render(<CalibrationAccuracy quality={quality(6, 55, 'center_r')} />)
    expect(screen.getByRole('alert')).toHaveTextContent('«Центр справа»')
    expect(screen.queryByText(/Від 6 точок/)).not.toBeInTheDocument()
  })
})

describe('projectPoint', () => {
  // Same numbers as Lens(-0.2, 1920, 1080).undistort in the backend.
  it('straightens the pixel before the homography', () => {
    const homography = [
      [1, 0, 0],
      [0, 1, 0],
      [0, 0, 1],
    ]
    expect(projectPoint({ homography, lens: null }, 1800, 900)).toEqual({ x_m: 1800, y_m: 900 })
    const { x_m, y_m } = projectPoint(
      { homography, lens: { strength: -0.2, width: 1920, height: 1080 } },
      1800,
      900,
    )
    expect(x_m).toBeCloseTo(1934.123, 2)
    expect(y_m).toBeCloseTo(957.481, 2)
  })
})
