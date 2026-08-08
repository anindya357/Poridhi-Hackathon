import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { HoldCountdown } from './HoldCountdown'

describe('HoldCountdown', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-08-08T12:00:00Z'))
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('uses the backend clock offset and reports expiration once', () => {
    const onElapsed = vi.fn()
    render(
      <HoldCountdown
        serverTime="2026-08-08T12:01:00Z"
        expiresAt="2026-08-08T12:01:05Z"
        onElapsed={onElapsed}
      />,
    )

    expect(screen.getByText('0:05')).toBeInTheDocument()

    act(() => vi.advanceTimersByTime(5_000))

    expect(screen.getByText('0:00')).toBeInTheDocument()
    expect(onElapsed).toHaveBeenCalledTimes(1)

    act(() => vi.advanceTimersByTime(5_000))
    expect(onElapsed).toHaveBeenCalledTimes(1)
  })
})
