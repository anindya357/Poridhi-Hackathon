import { useCallback, useEffect, useMemo, useState } from 'react'

interface HoldCountdownProps {
  expiresAt: string
  serverTime: string
  onElapsed?: () => void
}

export function HoldCountdown({ expiresAt, serverTime, onElapsed }: HoldCountdownProps) {
  const clockOffset = useMemo(() => new Date(serverTime).getTime() - Date.now(), [serverTime])
  const remaining = useCallback(
    () => Math.max(0, new Date(expiresAt).getTime() - (Date.now() + clockOffset)),
    [clockOffset, expiresAt],
  )
  const [remainingMs, setRemainingMs] = useState(remaining)

  useEffect(() => {
    setRemainingMs(remaining())
    const interval = window.setInterval(() => {
      const next = remaining()
      setRemainingMs(next)
      if (next === 0) {
        window.clearInterval(interval)
        onElapsed?.()
      }
    }, 1000)
    return () => window.clearInterval(interval)
  }, [onElapsed, remaining])

  const seconds = Math.ceil(remainingMs / 1000)
  const minutesPart = Math.floor(seconds / 60)
  const secondsPart = String(seconds % 60).padStart(2, '0')

  return (
    <div className={`countdown ${remainingMs < 30_000 ? 'countdown--urgent' : ''}`}>
      <span className="meta-label">Hold expires in</span>
      <strong aria-live="polite">
        {minutesPart}:{secondsPart}
      </strong>
      <small>Synced to CinemaSeat server time</small>
    </div>
  )
}
