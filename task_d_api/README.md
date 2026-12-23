# Task D: HTTP API

A FastAPI service over the policy assistant (A), the agent (B) and anomaly detection (C). It implements every endpoint in the supplied `mock_api_openapi.yaml`, plus the assistant, approvals and staff endpoints. Nothing here can cancel, refund or change a booking.

## Setup and run
From the project root:
```
python3 -m venv .venv
.venv/bin/pip install -r task_d_api/requirements.lock
.venv/bin/python -m task_d_api secret      # put the result in .env as API_TOKEN_SECRET=...
.venv/bin/python -m task_d_api serve       # http://localhost:8000, interactive docs at /docs
```
In a second terminal:
```
TOKEN=$(.venv/bin/python -m task_d_api token CUS-0045)
curl localhost:8000/bookings/BK-000178 -H "Authorization: Bearer $TOKEN"
```
Test users are listed in the [Task B README](../task_b_agent/README.md). [API_EXAMPLES.md](API_EXAMPLES.md) has real requests and responses. Regenerate it with `python -m task_d_api examples`.

## Test it
```
.venv/bin/python -m pytest task_d_api      # 45 tests, no secret or model needed
```

## Endpoints
| Endpoint | Who | Purpose |
|---|---|---|
| `GET /health` | anyone | Is it running |
| `GET /bookings/{id}` | owner, delegate, staff in scope | Booking details |
| `POST /bookings/{id}/cancellation-review` | same | Ask for a human review (202) |
| `POST /bookings/{id}/change-proposal` | same | Propose a change (201) |
| `GET /bookings/{id}/events` | same | Audit events. Customers see only their own requests, without staff names |
| `POST /assistant/messages` | any user | Chat |
| `POST /assistant/messages/stream` | any user | The same chat as server-sent events. Used by the [chat UI](../chat_ui/README.md) |
| `GET /assistant/workflows/{id}`, `POST .../resume` | whoever started it | Check or continue |
| `GET /approvals`, `POST /approvals/{id}/decision` | approvers in scope | Human decision |
| `GET /bookings/{id}/anomaly`, `GET /anomalies` | staff in scope | Unusual activity |
| `GET /metrics` | approvers | Latency, tokens and estimated cost |

## How requirements are met
| Requirement | How |
|---|---|
| Authentication | Signed tokens that expire. The role isn't read from the token: the server looks it up each time |
| Authorization | Task B checks access inside every booking tool call. The API adds role checks |
| Validation | Typed requests and responses. Unknown fields are rejected |
| Timeouts and retries | Each tool has a timeout. Read-only booking calls are retried once, writes never |
| Safe repeats | `idempotency_key`: same key, same result. After a 503, sending the same request again continues it |
| Errors | One format with a code, message and request ID. Values the caller sent are never echoed |
| Tracing | `X-Request-ID` is accepted or created, and links the response, logs and audit events |
| Logs | JSON lines with the route pattern, not the URL. No bodies, tokens, fares or booking IDs |
| Secrets | From the environment. The server won't start without a secret of 32+ characters |

**Choices worth explaining**
- **403 or 404?** Policy 08 says not to reveal whether a booking exists. So a missing booking also gives 403, except to staff who can see every city.
- **Chat returns 200 even when a request is refused.** The assistant did reply, and `status` holds the outcome. The booking endpoints use normal HTTP codes.
- **The direct cancellation endpoint has no "yes" step.** The caller names the booking and action exactly, so there is no message to misread. A human still has to approve it.

**Checked on a running server:** six identical requests sent at once created one approval. The ones that arrived while the first was in progress got a 409, "still being processed". The approval was still there after a restart, and the logs held no request text, tokens or fares.

## A failure and how it was fixed
**Symptom:** none in the tests. Reading the code while planning API timeouts showed that one Claude outage could cause four attempts.

**Diagnosis:** Task A retries its model call once, and Task B's tool runner retried the whole policy lookup again. Policy 14 allows one retry.

**Fix:** the policy tool no longer retries, because Task A already does. A test counts the calls.

## Known limitations
- The `token` command creates a token for any test user without a password. A real system needs an identity provider.
- No rate limiting, and no HTTPS. A gateway would normally provide both.
- Metrics are per process and reset on restart, except token usage, which is stored.
- With Claude enabled, a request can take well over a minute in the worst case. Production should queue such work.
- Cost is an estimate from Opus 5.6 list prices and has never been checked against a live call.
- If the process dies partway through a request, its idempotency key stays locked.
- Anomaly scores are calculated once, when the server starts.
