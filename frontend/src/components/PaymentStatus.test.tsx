import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { BookingStatus, PaymentDetailsResponse } from '../types'
import { PaymentStatus } from './PaymentStatus'

const expectedTitles: Record<BookingStatus, string> = {
  HELD: 'Seat held',
  OTP_VERIFIED: 'Ready for payment',
  PAYMENT_PENDING: 'Payment is processing',
  CONFIRMED: 'Booking confirmed',
  PAYMENT_FAILED: 'Payment failed',
  EXPIRED: 'Hold expired',
  REFUND_PENDING: 'Refund in progress',
  REFUNDED: 'Refund completed',
}

describe('PaymentStatus', () => {
  it.each(Object.entries(expectedTitles) as [BookingStatus, string][])(
    'renders an understandable %s state',
    (status, title) => {
      render(<PaymentStatus status={status} />)
      expect(screen.getByRole('status')).toHaveTextContent(title)
    },
  )

  it('shows inspectable asynchronous payment progress', () => {
    const details: PaymentDetailsResponse = {
      booking_id: 'booking-id',
      payment_attempt_id: 'attempt-id',
      payment_ref: 'payment-ref',
      gateway_payment_id: null,
      payment_status: 'PENDING',
      amount_minor: 45000,
      currency: 'BDT',
      job_status: 'RUNNING',
      attempts: 2,
      next_attempt_at: '2026-08-08T12:00:00Z',
      last_error: null,
    }

    render(<PaymentStatus status="PAYMENT_PENDING" details={details} />)

    const status = screen.getByRole('status')
    expect(status).toHaveTextContent('PENDING')
    expect(status).toHaveTextContent('running')
    expect(status).toHaveTextContent('2')
  })
})
