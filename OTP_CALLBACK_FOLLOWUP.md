# OTP Callback Follow-up Work

Status: Deferred for later implementation

## Purpose

Complete the OTP delivery integration described in `CinemaSeat_Gateway_Reference.pdf`.
The existing application can send and verify an OTP, but it does not currently receive the
gateway's simulated OTP-delivery callback.

## Important limitation

The supplied hackathon gateway does **not** send a real phone SMS. It simulates delivery by POSTing
the generated code to an application callback URL. Real SMS delivery would require a separate
provider such as Twilio, AWS SNS, Vonage, or a local telecom/SMS gateway.

In deterministic mode, the supplied gateway always generates code `123456`. In normal mode, the
code is randomized and approximately 10% of OTP deliveries are intentionally lost.

## Current behavior

The current backend sends:

```json
{
  "phone": "01700000000",
  "ref": "otp_..."
}
```

The gateway accepts the request and stores the OTP. Because no `callback_url` is provided, the
gateway only marks the OTP as delivered and logs its code inside the gateway container. The
application never receives a delivery callback.

Verification still works when the user manually enters `123456` in deterministic mode because the
backend submits that code to `POST /otp/verify`.

## Required gateway request

Update the backend's `POST /otp/send` request to include an internal Docker callback URL:

```json
{
  "phone": "01700000000",
  "ref": "otp_...",
  "callback_url": "http://backend:8000/api/v1/otp/callback"
}
```

The callback must use the `backend` Compose service hostname. `localhost` would point back to the
gateway container and would not reach the API.

## Expected callback payload

The supplied gateway sends:

```json
{
  "event_id": "evt_...",
  "ref": "otp_...",
  "code": "123456",
  "type": "OTP",
  "timestamp": "2026-08-08T11:03:22.418Z"
}
```

In deterministic mode, this normally arrives about 800 milliseconds after `/otp/send` is accepted.
In normal mode, delivery can be delayed or intentionally lost.

## Backend implementation checklist

- [ ] Add `OTP_CALLBACK_URL` to application settings and `.env.example`.
- [ ] Set the Compose value to `http://backend:8000/api/v1/otp/callback`.
- [ ] Pass `callback_url` from `OtpGatewayClient.send_otp()` to the gateway.
- [ ] Add a strict schema for the callback payload.
- [ ] Add `POST /api/v1/otp/callback`.
- [ ] Verify `X-Signature` as an HMAC-SHA256 of the exact raw request body using
      `GATEWAY_SECRET`.
- [ ] If supplied, verify that `X-Gateway-Event` matches the payload `event_id`.
- [ ] Locate the OTP challenge by its unique gateway `ref`.
- [ ] Persist callback `event_id` values and ignore duplicate delivery safely.
- [ ] Mark the matching challenge as delivered using database time.
- [ ] Return `200` for valid first and duplicate callbacks.
- [ ] Return a controlled error for an unknown `ref`, malformed payload, or invalid signature.
- [ ] Add structured logs for received, duplicate, rejected, and unknown OTP callbacks.

## Suggested database changes

Add delivery information to `otp_challenges`:

- `delivered_at`, nullable timestamp with timezone.
- `delivery_event_id`, nullable unique string; or use a separate callback-event table if multiple
  OTP delivery events must be retained.
- Optional `delivery_error` for operational visibility.

The application does not need to persist the plaintext OTP to verify it because verification stays
authoritative at the gateway. Avoid storing the code unless a local-only demo feature explicitly
requires it.

## Frontend behavior

- Show `OTP requested` immediately after the backend returns `202`.
- Show `Waiting for OTP delivery` until the callback is recorded.
- Allow resend only after the configured cooldown.
- Explain that normal gateway mode can intentionally lose a delivery.
- For local demonstrations only, the UI may label `123456` as the deterministic demo code.
- Never expose callback OTP codes as a production feature.

## Tests

- [ ] `/otp/send` includes the documented callback URL.
- [ ] The callback accepts the gateway's valid HMAC signature.
- [ ] An invalid or missing signature is rejected.
- [ ] A valid callback marks the correct OTP challenge delivered.
- [ ] A duplicate `event_id` returns `200` without repeating side effects.
- [ ] An unknown `ref` produces a controlled response and no database corruption.
- [ ] Deterministic mode delivers code `123456` through the callback path.
- [ ] Forced/lost delivery leaves the challenge pending and allows a later resend.
- [ ] OTP verification still calls the gateway and cannot be bypassed by forging delivery state.

## Exit criteria

- The gateway debug record and the backend both show the OTP as delivered.
- The callback URL is reachable through internal Docker DNS.
- Delivery callbacks are authenticated and idempotent.
- Users receive a clear waiting, delivered, lost/timeout, and resend experience.
- Documentation clearly distinguishes simulated callback delivery from real SMS delivery.
