import { useEffect, useState, type FormEvent } from 'react'

import { api, errorMessage } from '../api/client'
import { ErrorBanner } from './ErrorBanner'

interface OtpFormProps {
  bookingId: string
  initialPhone: string | null
  onVerified: () => void
}

export function OtpForm({ bookingId, initialPhone, onVerified }: OtpFormProps) {
  const [phone, setPhone] = useState(initialPhone ?? '')
  const [code, setCode] = useState('')
  const [sent, setSent] = useState(Boolean(initialPhone))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [cooldown, setCooldown] = useState(0)

  useEffect(() => {
    if (cooldown <= 0) return
    const timer = window.setInterval(() => setCooldown((value) => Math.max(0, value - 1)), 1000)
    return () => window.clearInterval(timer)
  }, [cooldown])

  async function send(event: FormEvent): Promise<void> {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const result = await api.sendOtp(bookingId, phone)
      setSent(true)
      setCooldown(result.retry_after_seconds)
    } catch (requestError) {
      setError(errorMessage(requestError))
    } finally {
      setBusy(false)
    }
  }

  async function verify(event: FormEvent): Promise<void> {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await api.verifyOtp(bookingId, code)
      onVerified()
    } catch (requestError) {
      setError(errorMessage(requestError))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flow-card">
      <div className="flow-card__heading">
        <span className="step-number">1</span>
        <div>
          <h2>Verify your phone</h2>
          <p>We use a one-time code. No account needed.</p>
        </div>
      </div>
      {error && <ErrorBanner title="OTP could not be completed" message={error} />}
      <form className="form-stack" onSubmit={send}>
        <label htmlFor="phone">Bangladeshi mobile number</label>
        <div className="input-action">
          <input
            id="phone"
            name="phone"
            type="tel"
            autoComplete="tel"
            placeholder="01712 345678"
            value={phone}
            onChange={(event) => setPhone(event.target.value)}
            disabled={busy}
            required
          />
          <button className="button button--secondary" disabled={busy || cooldown > 0} type="submit">
            {busy ? 'Sending…' : cooldown > 0 ? `Resend in ${cooldown}s` : sent ? 'Resend code' : 'Send code'}
          </button>
        </div>
      </form>
      {sent && (
        <form className="form-stack otp-verify" onSubmit={verify}>
          <label htmlFor="otp-code">6-digit verification code</label>
          <div className="input-action">
            <input
              id="otp-code"
              name="code"
              inputMode="numeric"
              autoComplete="one-time-code"
              pattern="[0-9]{6}"
              maxLength={6}
              placeholder="123456"
              value={code}
              onChange={(event) => setCode(event.target.value.replace(/\D/g, '').slice(0, 6))}
              disabled={busy}
              required
            />
            <button className="button button--primary" disabled={busy || code.length !== 6} type="submit">
              {busy ? 'Checking…' : 'Verify code'}
            </button>
          </div>
          <small className="form-hint">Local deterministic gateway code: 123456</small>
        </form>
      )}
    </div>
  )
}
