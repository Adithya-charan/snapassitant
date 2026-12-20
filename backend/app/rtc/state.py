"""Call lifecycle. One table of legal transitions; everything else is rejected."""
REQUESTED, WAITING, RINGING, ACCEPTED = "requested", "waiting_for_admin", "ringing", "accepted"
CONNECTING, CONNECTED = "connecting", "connected"
ENDED, REJECTED, FAILED, CANCELLED = "ended", "rejected", "failed", "cancelled"

TERMINAL = {ENDED, REJECTED, FAILED, CANCELLED}
PRE_ANSWER = {REQUESTED, WAITING, RINGING}               # nobody has picked up yet
SIGNALLING = {ACCEPTED, CONNECTING, CONNECTED}           # offers / answers / ICE are only relayed in these states
LIVE = PRE_ANSWER | SIGNALLING

TRANSITIONS: dict[str, set[str]] = {
    REQUESTED: {WAITING, RINGING, CANCELLED, FAILED},
    WAITING: {RINGING, CANCELLED, FAILED},
    RINGING: {ACCEPTED, REJECTED, CANCELLED, FAILED},
    ACCEPTED: {CONNECTING, ENDED, FAILED},
    CONNECTING: {CONNECTED, ENDED, FAILED},
    CONNECTED: {CONNECTING, ENDED, FAILED},               # CONNECTED -> CONNECTING = media was lost, trying to recover
}


def can(frm: str, to: str) -> bool:
    return to in TRANSITIONS.get(frm, set())
