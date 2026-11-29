# Payment Webhook Security & Verification Spec

## Overview
All inbound payment webhooks (Stripe, Adyen, Razorpay) terminate at `/webhooks/v1/payments/{provider}` behind the API Gateway. Every webhook handler MUST verify the cryptographic signature before parsing JSON or mutating order state.

## HMAC-SHA256 Signature Verification
1. Read the raw request body bytes (`await request.body()`) prior to any JSON deserialization.
2. Extract the `X-Webhook-Signature` header (format: `t=<unix_timestamp>,v1=<hex_hmac>`).
3. Reject requests where `abs(time.time() - int(t)) > 300` (5-minute replay window) with HTTP `401 Unauthorized`.
4. Compute `hmac.new(secret.encode(), f"{t}.".encode() + raw_body, hashlib.sha256).hexdigest()`.
5. Compare using `hmac.compare_digest(expected, received_v1)` to prevent timing side-channel attacks.

## Idempotency & Replay Protection
- Every webhook event includes a globally unique `event_id`.
- Before processing, acquire an atomic Redis key `webhook:seen:{event_id}` with `SET NX EX 86400` (24-hour TTL).
- If the key already exists, return HTTP `200 OK` immediately with `{"status": "duplicate_ignored"}` so the provider stops retrying.

## Secret Rotation Procedure
1. Add the new webhook signing secret as `PAYMENT_WEBHOOK_SECRET_NEXT` in AWS Secrets Manager.
2. Deploy the verification middleware supporting dual-secret validation (`current` OR `next`).
3. Rotate the secret in the payment provider dashboard.
4. Remove `PAYMENT_WEBHOOK_SECRET_NEXT` after 24 hours once all in-flight retries complete.
