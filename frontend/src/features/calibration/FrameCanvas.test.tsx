import { act, createEvent, fireEvent, render as renderPlain, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ThemeProvider } from '@/app/theme'
import '@/i18n'
import { FrameCanvas } from './FrameCanvas'

const render = (ui: React.ReactElement) => renderPlain(ui, { wrapper: ThemeProvider })

class FakeImage {
  static all: FakeImage[] = []
  onload: (() => void) | null = null
  onerror: (() => void) | null = null
  naturalWidth = 100
  naturalHeight = 50
  src = ''
  constructor() {
    FakeImage.all.push(this)
  }
}
const requested = () => FakeImage.all.filter((image) => image.src).map((image) => image.src)
const finish = (kind: 'onload' | 'onerror') => act(() => FakeImage.all.at(-1)![kind]?.())

const props = (src: string, onPlace: () => void) => ({
  src,
  placedPoints: {},
  selectedName: 'corner_bl',
  onPlace,
})

function click(container: HTMLElement) {
  const canvas = container.querySelector('canvas')!
  fireEvent.mouseDown(canvas, { clientX: 5, clientY: 5 })
  fireEvent.mouseUp(canvas, { clientX: 5, clientY: 5 })
}

describe('FrameCanvas', () => {
  beforeEach(() => {
    FakeImage.all = []
    vi.useFakeTimers()
    vi.stubGlobal('Image', FakeImage)
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('ignores clicks while the old frame is still shown', () => {
    const onPlace = vi.fn()
    const { container, rerender } = render(<FrameCanvas {...props('/f/0', onPlace)} />)
    act(() => void vi.advanceTimersByTime(0))
    finish('onload')
    click(container)
    expect(onPlace).toHaveBeenCalledTimes(1)

    rerender(<FrameCanvas {...props('/f/1', onPlace)} />)
    expect(screen.getByRole('status')).toBeInTheDocument()
    click(container)
    expect(onPlace).toHaveBeenCalledTimes(1)

    act(() => void vi.advanceTimersByTime(200))
    finish('onload')
    click(container)
    expect(onPlace).toHaveBeenCalledTimes(2)
  })

  it('loads only the frame the slider rests on', () => {
    const { rerender } = render(<FrameCanvas {...props('/f/0', vi.fn())} />)
    act(() => void vi.advanceTimersByTime(0))
    for (let idx = 1; idx <= 20; idx += 1) {
      rerender(<FrameCanvas {...props(`/f/${idx}`, vi.fn())} />)
      act(() => void vi.advanceTimersByTime(20))
    }
    act(() => void vi.advanceTimersByTime(200))
    expect(requested()).toEqual(['/f/20'])
  })

  it('says when a frame cannot be loaded and tries again', () => {
    render(<FrameCanvas {...props('/f/9', vi.fn())} />)
    act(() => void vi.advanceTimersByTime(0))
    finish('onerror')
    expect(screen.getByRole('alert')).toHaveTextContent('Цей кадр не завантажився')
    fireEvent.click(screen.getByRole('button', { name: 'Спробувати ще' }))
    act(() => void vi.advanceTimersByTime(200))
    finish('onload')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('zooms without scrolling the page', () => {
    const { container } = render(<FrameCanvas {...props('/a', vi.fn())} />)
    const canvas = container.querySelector('canvas')!
    const wheel = createEvent.wheel(canvas, { deltaY: 100, cancelable: true })
    fireEvent(canvas, wheel)
    expect(wheel.defaultPrevented).toBe(true)
  })
})
