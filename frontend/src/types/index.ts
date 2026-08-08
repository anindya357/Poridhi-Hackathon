export type SeatStatus = 'AVAILABLE' | 'HELD' | 'BOOKED'

export type BookingStatus =
  | 'HELD'
  | 'OTP_VERIFIED'
  | 'PAYMENT_PENDING'
  | 'CONFIRMED'
  | 'PAYMENT_FAILED'
  | 'EXPIRED'
  | 'REFUND_PENDING'
  | 'REFUNDED'

export type PaymentAttemptStatus =
  | 'CREATED'
  | 'PENDING'
  | 'SUCCEEDED'
  | 'FAILED'
  | 'REFUND_PENDING'
  | 'REFUNDED'

export type JobStatus = 'PENDING' | 'RUNNING' | 'DONE' | 'FAILED'

export interface Movie {
  id: string
  title: string
  duration_minutes: number | null
  poster_url: string | null
}

export interface MoviesResponse {
  movies: Movie[]
}

export interface Showtime {
  id: string
  starts_at: string
  screen_id: string
  screen_name: string
  theatre_id: string
  theatre_name: string
  theatre_location: string
}

export interface MovieShowtimesResponse {
  movie: Movie
  showtimes: Showtime[]
}

export interface Seat {
  seat_id: string
  label: string
  row_label: string
  seat_number: number
  price_minor: number
  currency: string
  status: SeatStatus
  held_until: string | null
}

export interface SeatMapResponse {
  showtime_id: string
  server_time: string
  seats: Seat[]
}

export interface HoldResponse {
  booking_id: string
  booking_ref: string
  showtime_id: string
  seat_id: string
  status: BookingStatus
  amount_minor: number
  currency: string
  server_time: string
  expires_at: string
}

export interface BookingResponse {
  booking_id: string
  booking_ref: string
  showtime_id: string
  seat_id: string
  seat_label: string
  status: BookingStatus
  phone: string | null
  amount_minor: number
  currency: string
  hold_expires_at: string
  otp_verified_at: string | null
  server_time: string
}

export interface OtpSendResponse {
  ref: string
  status: 'SENT'
  retry_after_seconds: number
}

export interface OtpVerifyResponse {
  verified: true
  status: 'OTP_VERIFIED'
  verified_at: string
}

export interface PaymentPendingResponse {
  booking_id: string
  booking_ref: string
  payment_attempt_id: string
  payment_ref: string
  status: 'PAYMENT_PENDING'
  amount_minor: number
  currency: string
  server_time: string
}

export interface PaymentDetailsResponse {
  booking_id: string
  payment_attempt_id: string
  payment_ref: string
  gateway_payment_id: string | null
  payment_status: PaymentAttemptStatus
  amount_minor: number
  currency: string
  job_status: JobStatus
  attempts: number
  next_attempt_at: string
  last_error: string | null
}

export interface ErrorEnvelope {
  error: {
    code: string
    message: string
    details: unknown
  }
}
