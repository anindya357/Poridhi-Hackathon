import { useCallback, useEffect, useMemo, useState } from 'react'

import { api, ApiClientError, errorMessage } from '../api/client'
import { AppLink } from '../components/AppLink'
import { ErrorBanner } from '../components/ErrorBanner'
import { LoadingState } from '../components/LoadingState'
import { SeatGrid } from '../components/SeatGrid'
import { useDocumentTitle } from '../hooks/useDocumentTitle'
import { navigate } from '../router'
import type { Seat, SeatMapResponse } from '../types'
import { formatMoney } from '../utils/format'

export function SeatMapPage({ showtimeId }: { showtimeId: string }) {
  useDocumentTitle('Choose a seat')
  const [seatMap, setSeatMap] = useState<SeatMapResponse | null>(null)
  const [selectedSeatId, setSelectedSeatId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [holding, setHolding] = useState(false)
  const [requestKey, setRequestKey] = useState(0)

  const loadSeats = useCallback(async (signal?: AbortSignal) => {
    try {
      const response = await api.seats(showtimeId, signal)
      setSeatMap(response)
      setError(null)
      setSelectedSeatId((current) => {
        if (!current) return null
        return response.seats.some((seat) => seat.seat_id === current && seat.status === 'AVAILABLE')
          ? current
          : null
      })
    } catch (requestError) {
      if (!signal?.aborted) setError(errorMessage(requestError))
    }
  }, [showtimeId])

  useEffect(() => {
    const controller = new AbortController()
    void loadSeats(controller.signal)
    const interval = window.setInterval(() => void loadSeats(), 2500)
    return () => {
      controller.abort()
      window.clearInterval(interval)
    }
  }, [loadSeats, requestKey])

  const selectedSeat = useMemo(
    () => seatMap?.seats.find((seat) => seat.seat_id === selectedSeatId) ?? null,
    [seatMap, selectedSeatId],
  )

  function selectSeat(seat: Seat): void {
    setSelectedSeatId((current) => current === seat.seat_id ? null : seat.seat_id)
    setNotice(null)
  }

  async function holdSeat(): Promise<void> {
    if (!selectedSeat) return
    setHolding(true)
    setError(null)
    setNotice(null)
    try {
      const hold = await api.hold(showtimeId, selectedSeat.seat_id)
      navigate(`/bookings/${hold.booking_id}`)
    } catch (requestError) {
      if (requestError instanceof ApiClientError && requestError.code === 'SEAT_UNAVAILABLE') {
        setNotice('Seat was just taken. The seat map has been refreshed.')
        setSelectedSeatId(null)
        await loadSeats()
      } else {
        setError(errorMessage(requestError))
      }
    } finally {
      setHolding(false)
    }
  }

  return (
    <main className="page-shell page-shell--wide">
      <AppLink className="back-link" href="/">← Change movie</AppLink>
      <header className="page-header page-header--split">
        <div>
          <p className="eyebrow">Live seat map</p>
          <h1>Choose one seat.</h1>
          <p className="lede">Availability refreshes automatically every 2.5 seconds.</p>
        </div>
        <span className="live-badge"><i />Live</span>
      </header>

      {notice && <ErrorBanner title="Seat was just taken" message={notice} />}
      {error && <ErrorBanner message={error} onRetry={() => setRequestKey((value) => value + 1)} />}
      {!seatMap && !error && <LoadingState label="Loading the seat map…" />}
      {seatMap?.seats.length === 0 && (
        <div className="empty-state"><h2>No seats configured</h2><p>This screen has no seats yet.</p></div>
      )}
      {seatMap && seatMap.seats.length > 0 && (
        <div className="seat-layout">
          <SeatGrid seats={seatMap.seats} selectedSeatId={selectedSeatId} onSelect={selectSeat} />
          <aside className="selection-card">
            <p className="meta-label">Your selection</p>
            {selectedSeat ? (
              <>
                <strong className="selection-card__seat">Seat {selectedSeat.label}</strong>
                <span>{formatMoney(selectedSeat.price_minor, selectedSeat.currency)}</span>
                <p>Held for a limited time after you continue.</p>
                <button className="button button--primary button--full" type="button" disabled={holding} onClick={holdSeat}>
                  {holding ? 'Claiming seat…' : 'Hold this seat'}
                </button>
              </>
            ) : (
              <p>Select one available seat to continue.</p>
            )}
          </aside>
        </div>
      )}
    </main>
  )
}
