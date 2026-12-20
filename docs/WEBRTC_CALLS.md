# Human voice calls (WebRTC): student <-> administrator, laptop to laptop

A student on the existing website asks for a person; an administrator in the existing Admin Panel accepts; they talk, with audio going
**browser-to-browser over WebRTC**. No phone, no telephone provider, no separate agent app, **no LiveKit, no n8n in the audio path**.

```
 Student browser ──── audio (SRTP, peer-to-peer; via TURN only if a direct path is impossible) ────  Admin browser
        │  WSS signalling (SDP offer/answer, ICE, call state)                               │
        └──────────────────────────►  FastAPI  ◄──────────────────────────────────────────┘
                                      authz · state machine · PostgreSQL · short-lived TURN credentials
```

Audio never touches FastAPI: the WebSocket carries only small JSON signalling messages.

## How it fits the existing system (nothing duplicated)

| Concern | Reused | Added |
|---|---|---|
| Users / auth | `users`, JWT access token | WebSocket auth (token in the first message, not the URL) |
| Support case | `conversations`, `messages`, `escalations`, `support_tickets` | conversation status `human` while a person handles it |
| Calls table | `calls` (existing) | `transport`, `initiated_by`, `student_id`, `admin_user_id`, `accepted_at`, `connected_at`, `failure_reason`, `duration_s`; `call_events` audit table (Alembic `a7c3e91d5b20`) |
| Admin Panel | `/agent` queue + case context | Accept / Reject / Assign, chat box, Start voice call, Mark resolved, incoming-call dialog |
| Student UI | floating assistant + `/student` page | human-support card, Request a voice call, incoming-call dialog, call pill |

Handover: accepting a request flips the *same* conversation to `human` (no new conversation, user or ticket); the AI stops answering
and student messages go to the admin; the admin sees the full AI conversation, diagnosis, evidence and previous attempts. Voice is optional: chat works with or without a call.
`CALL_TRANSPORT=livekit` keeps the earlier LiveKit room path available (its tests still run); the default is `webrtc`.

## Call lifecycle (persisted; every transition is a `call_events` row)

`REQUESTED → WAITING_FOR_ADMIN → RINGING → ACCEPTED → CONNECTING → CONNECTED → ENDED`, plus `REJECTED`, `CANCELLED`, `FAILED`.
`CONNECTED` is recorded **only after both browsers report their `RTCPeerConnection` is `connected`**. If media drops it returns to
`CONNECTING` (the UI says "Connection interrupted · reconnecting audio…") and the caller restarts ICE; after repeated failure the call is `FAILED` with a reason.
Terminal states are final and idempotent (a second "end" returns the same result). A "call ended" message is only shown once the server has recorded the end.
Timeouts (env-tunable): waiting for an admin 180 s, ringing 60 s, connecting 45 s, participant offline 30 s.
Call start/connect/end/failure are written as system messages into the same conversation (no audio is ever recorded or stored; SDP/ICE are never persisted).

## WebSocket protocol — `wss://<host>/api/v1/rtc/ws`

First client message must be `{"type":"auth","token":"<access token>"}` (8 s limit, then `4401`). Server replies `session.ready` with the live call (state recovery on every reconnect).
Client → server: `call.request` `call.accept` `call.reject` `call.cancel` `call.end` `call.offer` `call.answer` `call.ice_candidate` `call.connected` `call.disconnected` `call.failed` `sync` `ping`.
Server → client: `call.requested` `call.ringing` `call.accepted` `call.rejected` `call.cancelled` `call.connecting` `call.connected` `call.disconnected` `call.ended` `call.failed`, relayed `call.offer/answer/ice_candidate` (`from`), `chat.message`, `queue.changed`, `error`.
Every relayed message is checked: authenticated user · is a participant (otherwise `not_found`, identical to "no such call") · call in a signalling state · only the caller sends the offer, only the callee the answer · schema + size limits (SDP 20 kB, candidate 2 kB) · duplicate `id`s are dropped · 240 msgs / 10 s per socket · Origin must be allowed.
REST mirrors the lifecycle (`POST /rtc/calls`, `/accept`, `/reject`, `/cancel`, `/end`, `/fail`, `GET /rtc/calls/{id}`, `/events`, `/rtc/config`) with participant-only access, rate limits and idempotent transitions.

## Configuration (`.env`, git-ignored; see `.env.example`)

| Variable | Meaning |
|---|---|
| `STUN_URLS` | comma-separated STUN servers (default: Google public STUN) |
| `TURN_URLS`, `TURN_SHARED_SECRET`, `TURN_TTL_S` | your TURN relay. The browser receives `username=<expiry>:<user id>` and `credential=HMAC-SHA1(secret, username)` valid for `TURN_TTL_S`; the secret is never sent to any client and nothing permanent is in the frontend |
| `RTC_FORCE_RELAY` | `true` forces relay-only (use it to prove TURN works) |

**TURN is optional but recommended for real deployments.** STUN alone works on most home/office networks; it fails behind symmetric NAT/strict firewalls
(common on campus, corporate and some mobile networks). Reference coturn config:

```
listen-port=3478
tls-listening-port=5349
use-auth-secret
static-auth-secret=<same value as TURN_SHARED_SECRET>
realm=turn.example.com
no-cli
```
No TURN server is bundled or configured in this repo; until you set `TURN_URLS`, the app reports `turn_configured: false` and uses STUN only.

## Two-laptop test (the real thing)

Browsers only allow the microphone on `https://` or `http://localhost`, so laptop B cannot use `http://<laptop A IP>:5173`. Use the built-in LAN HTTPS option:

1. Laptop A (runs everything): backend `backend/.venv/Scripts/python.exe -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000`, then
   `$env:LAN_HTTPS="1"; npm --prefix frontend run build; npm --prefix frontend run preview` (self-signed certificate, all interfaces).
2. Allow inbound TCP 5173 (and 8000 if you want direct API access) through Windows Firewall; find A's IP with `ipconfig`.
3. Laptop A: open `https://localhost:5173`, sign in as the agent (`agent1@demo.example.com`), set **Available**. Laptop B: open `https://<A's IP>:5173`, accept the certificate warning, sign in as a student, ask the assistant for a human, then **Request a voice call**.
4. Agent: **Accept request**, then **Accept** the incoming call. Both pills turn green (`connected`); speak both ways; try Mute, chat, End call, **Mark resolved**.
5. Watch `data-rx`/`data-tx` (call pill "details") or `chrome://webrtc-internals` for real inbound/outbound audio bytes; the pill shows whether the route is `direct` or `relay (TURN)`.

## Troubleshooting

* "Microphone needs a secure page" → you opened an `http://` LAN address; use the HTTPS steps above.
* "Microphone blocked" → click the lock icon in the address bar, allow the microphone, press **Retry microphone**.
* Stuck on "Connecting audio…" then "Call failed (network)" → no direct path (strict NAT/firewall/VPN): configure TURN.
* "Tap to hear the other person" → the browser blocked autoplay; tap it once.
* Corporate VPNs and some guest Wi-Fi block peer-to-peer UDP; try a phone hotspot or TURN over 443/TLS.
