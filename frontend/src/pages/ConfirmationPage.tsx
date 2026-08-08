import { useCallback, useEffect, useState } from 'react'

import { api, errorMessage } from '../api/client'
import { AppLink } from '../components/AppLink'
import { ErrorBanner } from '../components/ErrorBanner'
import { LoadingState } from '../components/LoadingState'
import { PaymentStatus } from '../components/PaymentStatus'
import { useDocumentTitle } from '../hooks/useDocumentTitle'
import type { BookingResponse } from '../types'
import { formatMoney } from '../utils/format'

export function ConfirmationPage({ bookingId }: { bookingId: string }) {
  useDocumentTitle('Booking confirmed')
  const [booking, setBooking] = useState<BookingResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [requestKey, setRequestKey] = useState(0)
  const retry = useCallback(() => setRequestKey((value) => value + 1), [])

  useEffect(() => {
    const controller = new AbortController()
    api.booking(bookingId, controller.signal)
      .then(setBooking)
      .catch((requestError: unknown) => {
        if (!controller.signal.aborted) setError(errorMessage(requestError))
      })
    return () => controller.abort()
  }, [bookingId, requestKey])

  return (
    <main className="page-shell confirmation-page">
      {error && <ErrorBanner message={error} onRetry={retry} />}
      {!booking && !error && <LoadingState label="Loading confirmation…" />}
      {booking?.status === 'CONFIRMED' && (
        <section className="confirmation-card">
          <div className="confirmation-mark" aria-hidden="true">✓</div>
          <p className="eyebrow">You're going to the movies</p>
          <h1>Seat {booking.seat_label} is yours.</h1>
          <p className="lede">Payment succeeded and CinemaSeat confirmed the booking exactly once.</p>
          <div className="confirmation-ticket">
            <div><span>Booking reference</span><strong>{booking.booking_ref}</strong></div>
            <div><span>Amount paid</span><strong>{formatMoney(booking.amount_minor, booking.currency)}</strong></div>
            <div><span>Seat</span><strong>{booking.seat_label}</strong></div>
          </div>
          <AppLink className="button button--primary" href="/">Book another movie</AppLink>
        </section>
      )}
      {booking && booking.status !== 'CONFIRMED' && (
        <section className="confirmation-card confirmation-card--status">
          <PaymentStatus status={booking.status} />
          <AppLink className="button button--secondary" href={`/bookings/${booking.booking_id}`}>
            Return to booking
          </AppLink>
        </section>
      )}
    </main>
  )
}
