import type { BookingStatus, PaymentDetailsResponse } from '../types'

const COPY: Record<BookingStatus, { title: string; detail: string }> = {
  HELD: { title: 'Seat held', detail: 'Verify your phone before the hold expires.' },
  OTP_VERIFIED: { title: 'Ready for payment', detail: 'Your phone is verified.' },
  PAYMENT_PENDING: {
    title: 'Payment is processing',
    detail: 'The gateway is working in the background. You can keep this page open.',
  },
  CONFIRMED: { title: 'Booking confirmed', detail: 'Your seat is officially booked.' },
  PAYMENT_FAILED: {
    title: 'Payment failed',
    detail: 'The seat was not confirmed. No successful charge was recorded.',
  },
  EXPIRED: { title: 'Hold expired', detail: 'This seat is available for someone else again.' },
  REFUND_PENDING: {
    title: 'Refund in progress',
    detail: 'Payment arrived too late to claim the seat. A refund has been queued automatically.',
  },
  REFUNDED: { title: 'Refund completed', detail: 'The gateway has confirmed your refund.' },
}

interface PaymentStatusProps {
  status: BookingStatus
  details?: PaymentDetailsResponse | null
}

export function PaymentStatus({ status, details }: PaymentStatusProps) {
  const copy = COPY[status]
  return (
    <div className={`status-panel status-panel--${status.toLowerCase()}`} role="status">
      <span className="status-panel__pulse" aria-hidden="true" />
      <div>
        <p className="meta-label">Booking status</p>
        <h2>{copy.title}</h2>
        <p>{copy.detail}</p>
        {details && (
          <dl className="status-meta">
            <div><dt>Payment</dt><dd>{details.payment_status.replace('_', ' ')}</dd></div>
            <div><dt>Job</dt><dd>{details.job_status.toLowerCase()}</dd></div>
            <div><dt>Attempts</dt><dd>{details.attempts}</dd></div>
          </dl>
        )}
      </div>
    </div>
  )
}
