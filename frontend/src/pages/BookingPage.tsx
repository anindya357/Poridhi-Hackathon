import { useCallback, useEffect, useState } from 'react'

import { api, errorMessage } from '../api/client'
import { AppLink } from '../components/AppLink'
import { ErrorBanner } from '../components/ErrorBanner'
import { HoldCountdown } from '../components/HoldCountdown'
import { LoadingState } from '../components/LoadingState'
import { OtpForm } from '../components/OtpForm'
import { PaymentStatus } from '../components/PaymentStatus'
import { useDocumentTitle } from '../hooks/useDocumentTitle'
import { navigate } from '../router'
import type { BookingResponse, PaymentDetailsResponse } from '../types'
import { formatMoney } from '../utils/format'

const PAYMENT_VISIBLE_STATUSES = new Set([
  'PAYMENT_PENDING',
  'CONFIRMED',
  'PAYMENT_FAILED',
  'REFUND_PENDING',
  'REFUNDED',
])

export function BookingPage({ bookingId }: { bookingId: string }) {
  useDocumentTitle('Complete booking')
  const [booking, setBooking] = useState<BookingResponse | null>(null)
  const [payment, setPayment] = useState<PaymentDetailsResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [paying, setPaying] = useState(false)
  const [requestKey, setRequestKey] = useState(0)

  const refresh = useCallback(async (signal?: AbortSignal) => {
    try {
      const nextBooking = await api.booking(bookingId, signal)
      setBooking(nextBooking)
      setError(null)
      if (nextBooking.status === 'CONFIRMED') {
        navigate(`/confirmation/${bookingId}`, true)
        return
      }
      if (PAYMENT_VISIBLE_STATUSES.has(nextBooking.status)) {
        try {
          setPayment(await api.payment(bookingId, signal))
        } catch (paymentError) {
          if (!signal?.aborted) setError(errorMessage(paymentError))
        }
      }
    } catch (requestError) {
      if (!signal?.aborted) setError(errorMessage(requestError))
    }
  }, [bookingId])

  useEffect(() => {
    const controller = new AbortController()
    void refresh(controller.signal)
    const interval = window.setInterval(() => void refresh(), 1500)
    return () => {
      controller.abort()
      window.clearInterval(interval)
    }
  }, [refresh, requestKey])

  async function startPayment(): Promise<void> {
    setPaying(true)
    setError(null)
    try {
      await api.pay(bookingId)
      await refresh()
    } catch (requestError) {
      setError(errorMessage(requestError))
    } finally {
      setPaying(false)
    }
  }

  const holdIsActive = booking && ['HELD', 'OTP_VERIFIED', 'PAYMENT_PENDING'].includes(booking.status)

  return (
    <main className="page-shell page-shell--narrow">
      <AppLink className="back-link" href="/">← Start over</AppLink>
      <header className="page-header">
        <p className="eyebrow">Secure checkout</p>
        <h1>Finish your booking.</h1>
        <p className="lede">Your seat is held while you verify and pay.</p>
      </header>

      {error && (
        <ErrorBanner message={error} onRetry={() => setRequestKey((value) => value + 1)} />
      )}
      {!booking && !error && <LoadingState label="Loading your booking…" />}
      {booking && (
        <div className="booking-layout">
          <section className="booking-main">
            {holdIsActive && (
              <HoldCountdown
                expiresAt={booking.hold_expires_at}
                serverTime={booking.server_time}
                onElapsed={() => void refresh()}
              />
            )}

            {booking.status === 'HELD' && (
              <OtpForm bookingId={bookingId} initialPhone={booking.phone} onVerified={() => void refresh()} />
            )}

            {booking.status === 'OTP_VERIFIED' && (
              <div className="flow-card">
                <div className="flow-card__heading">
                  <span className="step-number">2</span>
                  <div>
                    <h2>Pay securely</h2>
                    <p>Your phone is verified. The gateway will process payment asynchronously.</p>
                  </div>
                </div>
                <button className="button button--primary button--full" type="button" disabled={paying} onClick={startPayment}>
                  {paying ? 'Starting payment…' : `Pay ${formatMoney(booking.amount_minor, booking.currency)}`}
                </button>
              </div>
            )}

            {booking.status !== 'HELD' && booking.status !== 'OTP_VERIFIED' && (
              <PaymentStatus status={booking.status} details={payment} />
            )}

            {['PAYMENT_FAILED', 'EXPIRED', 'REFUNDED'].includes(booking.status) && (
              <AppLink className="button button--secondary" href="/">Choose another showing</AppLink>
            )}
          </section>

          <aside className="booking-summary">
            <p className="meta-label">Booking summary</p>
            <div className="ticket-seat">
              <span>Seat</span>
              <strong>{booking.seat_label}</strong>
            </div>
            <dl>
              <div><dt>Total</dt><dd>{formatMoney(booking.amount_minor, booking.currency)}</dd></div>
              <div><dt>Reference</dt><dd>{booking.booking_ref}</dd></div>
              <div><dt>Status</dt><dd>{booking.status.replaceAll('_', ' ')}</dd></div>
            </dl>
          </aside>
        </div>
      )}
    </main>
  )
}
