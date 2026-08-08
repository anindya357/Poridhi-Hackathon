import type {
  BookingResponse,
  ErrorEnvelope,
  HoldResponse,
  MoviesResponse,
  MovieShowtimesResponse,
  OtpSendResponse,
  OtpVerifyResponse,
  PaymentDetailsResponse,
  PaymentPendingResponse,
  SeatMapResponse,
} from '../types'

export class ApiClientError extends Error {
  readonly status: number
  readonly code: string
  readonly details: unknown

  constructor(status: number, code: string, message: string, details: unknown = null) {
    super(message)
    this.name = 'ApiClientError'
    this.status = status
    this.code = code
    this.details = details
  }
}

interface RequestOptions {
  method?: 'GET' | 'POST'
  body?: unknown
  signal?: AbortSignal
}

async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  let response: Response
  try {
    response = await fetch(path, {
      method: options.method ?? 'GET',
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      headers: options.body === undefined ? undefined : { 'Content-Type': 'application/json' },
      signal: options.signal,
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw error
    }
    throw new ApiClientError(0, 'NETWORK_ERROR', 'Cannot reach CinemaSeat. Check your connection.')
  }

  const data = (await response.json().catch(() => null)) as T | ErrorEnvelope | null
  if (!response.ok) {
    const envelope = data as ErrorEnvelope | null
    throw new ApiClientError(
      response.status,
      envelope?.error?.code ?? 'REQUEST_FAILED',
      envelope?.error?.message ?? 'The request could not be completed.',
      envelope?.error?.details,
    )
  }
  if (data === null) {
    throw new ApiClientError(response.status, 'INVALID_RESPONSE', 'CinemaSeat returned no data.')
  }
  return data as T
}

export const api = {
  movies: (signal?: AbortSignal) => apiRequest<MoviesResponse>('/api/v1/movies', { signal }),
  showtimes: (movieId: string, signal?: AbortSignal) =>
    apiRequest<MovieShowtimesResponse>(`/api/v1/movies/${movieId}/showtimes`, { signal }),
  seats: (showtimeId: string, signal?: AbortSignal) =>
    apiRequest<SeatMapResponse>(`/api/v1/showtimes/${showtimeId}/seats`, { signal }),
  hold: (showtimeId: string, seatId: string) =>
    apiRequest<HoldResponse>(`/api/v1/showtimes/${showtimeId}/holds`, {
      method: 'POST',
      body: { seat_id: seatId },
    }),
  booking: (bookingId: string, signal?: AbortSignal) =>
    apiRequest<BookingResponse>(`/api/v1/bookings/${bookingId}`, { signal }),
  sendOtp: (bookingId: string, phone: string) =>
    apiRequest<OtpSendResponse>(`/api/v1/bookings/${bookingId}/otp/send`, {
      method: 'POST',
      body: { phone },
    }),
  verifyOtp: (bookingId: string, code: string) =>
    apiRequest<OtpVerifyResponse>(`/api/v1/bookings/${bookingId}/otp/verify`, {
      method: 'POST',
      body: { code },
    }),
  pay: (bookingId: string) =>
    apiRequest<PaymentPendingResponse>(`/api/v1/bookings/${bookingId}/pay`, {
      method: 'POST',
    }),
  payment: (bookingId: string, signal?: AbortSignal) =>
    apiRequest<PaymentDetailsResponse>(`/api/v1/bookings/${bookingId}/payment`, { signal }),
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiClientError) return error.message
  return 'Something unexpected happened. Please try again.'
}
