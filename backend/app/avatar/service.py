"""Beyond Presence avatar: the server-side half. Optional: any failure leaves the ordinary AI voice working.

How the provider actually works (read from the official livekit-agents / livekit-plugins-bey 1.9.6 sources and confirmed with live sessions, see
docs/audit/evidence/avatar-*.txt):

  1. The avatar worker is started with  POST https://api.bey.dev/v1/sessions {transport: "livekit", avatar_id, url, token}.  Its token must be a
     participant of kind AGENT carrying the attribute `lk.publish_on_behalf=<identity of our own agent participant>`; without that the worker
     never starts publishing (this was the original bug: a plain participant token produced a room with no video and no audio).
  2. Our agent participant (kind AGENT, joined by this module) sends the speech to the worker as 16 kHz mono PCM16 over a LiveKit BYTE STREAM
     (topic `lk.audio_stream`, attributes sample_rate / num_channels; one stream per utterance, closing the stream ends the segment).
  3. The worker reports back over RPC (`lk.playback_started`, `lk.playback_finished` {playback_position, interrupted}); we can interrupt it
     with the RPC `lk.clear_buffer`.
  4. The worker publishes the lip-synchronised audio AND video. The student's browser only subscribes to them.

Beyond Presence bills per session second, so every session is also ended by a watchdog: when the student's browser leaves, when the maximum
duration is reached, or when the avatar or our own connection disappears. Nothing is recorded; speech audio exists in memory for one utterance."""
from __future__ import annotations

import asyncio
import concurrent.futures
import json
import logging
import threading
import time
import uuid

from livekit import rtc

from app.avatar import pcm as pcm_mod
from app.config import get_settings
from app.integrations import beyond_presence as bey
from app.integrations import livekit as lkint
from app.integrations import sarvam

log = logging.getLogger("resolveiq.avatar")

AGENT_IDENTITY = "resolveiq-agent"        # our participant (kind agent)
AVATAR_IDENTITY = "bey-avatar-agent"      # the Beyond Presence worker (kind agent, publishes on behalf of AGENT_IDENTITY)
ATTR_PUBLISH_ON_BEHALF = "lk.publish_on_behalf"
AUDIO_TOPIC = "lk.audio_stream"
RPC_PLAYBACK_FINISHED = "lk.playback_finished"
RPC_PLAYBACK_STARTED = "lk.playback_started"
RPC_CLEAR_BUFFER = "lk.clear_buffer"
RATE = pcm_mod.TARGET_RATE
CHUNK_BYTES = RATE * 2 // 10              # 100 ms of mono PCM16
WATCHDOG_EVERY_S = 3.0


class AvatarUnavailable(RuntimeError):
    """The message is safe to show to the student; the caller adds that voice-only mode keeps working."""


class SessionNotFound(LookupError):
    pass


# ------------------------------------------------------------------------------------------------ one room = one avatar session
class AvatarRoom:
    """Our agent participant inside one avatar room. All coroutines run on the avatar event loop."""

    def __init__(self, room: str, user_id: uuid.UUID, student_identity: str, url: str) -> None:
        self.session_id = ""                         # the Beyond Presence session id, set once the provider answers
        self.room, self.user_id, self.student_identity, self.url = room, user_id, student_identity, url
        self.rtc: rtc.Room | None = None             # created inside the avatar event loop, see connect()
        self.created = time.monotonic()
        self.send_lock: asyncio.Lock | None = None
        self.student_seen = False
        self.student_absent_since: float | None = self.created
        self.avatar_ready_once = False
        self.avatar_absent_since: float | None = None
        self.disconnected_since: float | None = None
        self.segments_sent = 0
        self.segments_finished = 0
        self.segments_interrupted = 0
        self.playback_started = 0
        self.last_finished: dict | None = None
        self.speaking_until = 0.0
        self.end_reason: str | None = None

    # -- provider -> us (RPC handlers; the caller must be the avatar worker)
    def _on_finished(self, data: rtc.RpcInvocationData) -> str:
        if data.caller_identity != AVATAR_IDENTITY:
            return "reject"
        try:
            ev = json.loads(data.payload or "{}")
        except ValueError:
            ev = {}
        self.segments_finished += 1
        interrupted = bool(ev.get("interrupted"))
        self.segments_interrupted += int(interrupted)
        self.last_finished = {"playback_position_s": ev.get("playback_position"), "interrupted": interrupted}
        if self.segments_finished >= self.segments_sent:
            self.speaking_until = 0.0
        return "ok"

    def _on_started(self, data: rtc.RpcInvocationData) -> str:
        if data.caller_identity != AVATAR_IDENTITY:
            return "reject"
        self.playback_started += 1
        return "ok"

    async def connect(self, token: str) -> None:
        self.rtc = rtc.Room(loop=asyncio.get_running_loop())
        self.send_lock = asyncio.Lock()
        await self.rtc.connect(self.url, token, options=rtc.RoomOptions(auto_subscribe=False))
        self.rtc.local_participant.register_rpc_method(RPC_PLAYBACK_FINISHED, self._on_finished)
        self.rtc.local_participant.register_rpc_method(RPC_PLAYBACK_STARTED, self._on_started)

    def avatar_ready(self) -> bool:
        if self.rtc is None:
            return False
        p = self.rtc.remote_participants.get(AVATAR_IDENTITY)
        return p is not None and any(pub.kind == rtc.TrackKind.KIND_VIDEO for pub in p.track_publications.values())

    async def wait_ready(self, timeout: float) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.avatar_ready():
                self.avatar_ready_once = True
                return True
            if self.rtc.connection_state != rtc.ConnectionState.CONN_CONNECTED:
                return False
            await asyncio.sleep(0.1)
        return False

    async def speak(self, pcm: bytes) -> float:
        """Queue one utterance (16 kHz mono PCM16). Returns its length in seconds."""
        if not self.avatar_ready():
            raise AvatarUnavailable("The avatar is not ready yet.")
        seconds = pcm_mod.duration_s(pcm)
        async with self.send_lock:
            writer = await self.rtc.local_participant.stream_bytes(
                name=f"AUDIO_{uuid.uuid4().hex[:12]}", topic=AUDIO_TOPIC, destination_identities=[AVATAR_IDENTITY],
                attributes={"sample_rate": str(RATE), "num_channels": "1"})
            self.segments_sent += 1
            try:
                for i in range(0, len(pcm), CHUNK_BYTES):
                    await writer.write(pcm[i:i + CHUNK_BYTES])
            finally:
                await writer.aclose()                # closing the stream marks the end of the segment
        self.speaking_until = max(self.speaking_until, time.monotonic()) + seconds
        return seconds

    async def interrupt(self) -> None:
        try:
            await self.rtc.local_participant.perform_rpc(destination_identity=AVATAR_IDENTITY, method=RPC_CLEAR_BUFFER, payload="")
        except Exception as e:  # noqa: BLE001 - interrupting is best effort
            log.info("avatar interrupt failed: %s", type(e).__name__)
        self.speaking_until = 0.0

    async def close(self) -> None:
        if self.rtc is None:
            return
        try:
            await asyncio.wait_for(self.rtc.disconnect(), 5)
        except Exception:  # noqa: BLE001
            pass

    def speaking(self) -> bool:
        return self.speaking_until > time.monotonic() and self.segments_finished < self.segments_sent

    def verdict(self, now: float, max_seconds: int) -> str | None:
        """Why this session must end now (None = healthy). Runs every few seconds on the avatar loop."""
        if now - self.created > max_seconds:
            return "max_duration"
        if self.rtc.connection_state != rtc.ConnectionState.CONN_CONNECTED:
            self.disconnected_since = self.disconnected_since or now
            if now - self.disconnected_since > 10:
                return "agent_disconnected"
        else:
            self.disconnected_since = None
        if self.student_identity in self.rtc.remote_participants:
            self.student_seen, self.student_absent_since = True, None
        else:
            self.student_absent_since = self.student_absent_since or now
            if now - self.student_absent_since > (20 if self.student_seen else 60):
                return "student_left" if self.student_seen else "student_never_joined"
        if self.avatar_ready_once and not self.avatar_ready():
            self.avatar_absent_since = self.avatar_absent_since or now
            if now - self.avatar_absent_since > 15:
                return "avatar_left"
        else:
            self.avatar_absent_since = None
        return None


# ------------------------------------------------------------------------------------------------ runtime + registry
class _Runtime:
    """One background event loop for every avatar room: the LiveKit SDK is asyncio based, API handlers are synchronous threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None

    def loop(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is None or self._loop.is_closed() or not self._loop.is_running():
                loop, ready = asyncio.new_event_loop(), threading.Event()

                def run() -> None:
                    asyncio.set_event_loop(loop)
                    loop.call_soon(ready.set)
                    loop.run_forever()
                threading.Thread(target=run, name="avatar-loop", daemon=True).start()
                ready.wait(5)
                asyncio.run_coroutine_threadsafe(_watchdog(), loop)
                self._loop = loop
            return self._loop

    def run(self, coro, timeout: float):
        fut = asyncio.run_coroutine_threadsafe(coro, self.loop())
        try:
            return fut.result(timeout)
        except (TimeoutError, concurrent.futures.TimeoutError) as e:
            fut.cancel()
            raise AvatarUnavailable("The avatar service timed out.") from e


_runtime = _Runtime()
_rooms: dict[str, AvatarRoom] = {}
_starting: set[uuid.UUID] = set()           # students whose avatar is being created right now (slots are reserved BEFORE anything billable starts)
_rooms_lock = threading.Lock()


def _snapshot() -> list[AvatarRoom]:
    with _rooms_lock:
        return list(_rooms.values())


async def _end_async(room: AvatarRoom, reason: str) -> None:
    """Disconnect our participant, end the provider session (billing stops), delete the LiveKit room. Idempotent, never raises."""
    room.end_reason = room.end_reason or reason
    with _rooms_lock:
        _rooms.pop(room.session_id, None)
    loop = asyncio.get_running_loop()
    await room.close()
    if room.session_id:
        await loop.run_in_executor(None, bey.end_session, room.session_id)
    try:
        await loop.run_in_executor(None, lkint.delete_room, room.room)
    except Exception:  # noqa: BLE001
        pass
    log.info("avatar session ended (%s) after %.0fs", reason, time.monotonic() - room.created)


async def _watchdog() -> None:
    while True:
        await asyncio.sleep(WATCHDOG_EVERY_S)
        max_s = get_settings().avatar_max_seconds
        for r in _snapshot():
            try:
                why = r.verdict(time.monotonic(), max_s)
                if why:
                    await _end_async(r, why)
            except Exception as e:  # noqa: BLE001 - one bad room must not stop the watchdog
                log.warning("avatar watchdog error: %s", type(e).__name__)


# ------------------------------------------------------------------------------------------------ public API (synchronous; called from API threads)
def start(user_id: uuid.UUID, user_name: str) -> dict:
    s = get_settings()
    if not (bey.configured() and s.livekit_url):
        raise AvatarUnavailable("Avatar is not configured.")
    with _rooms_lock:                                                      # reserve a slot: concurrent requests can never exceed the cap
        if user_id in _starting:
            raise AvatarUnavailable("Your avatar is already starting.")
        others = sum(1 for r in _rooms.values() if r.user_id != user_id)
        if others + len(_starting) >= s.avatar_max_sessions:
            raise AvatarUnavailable("The avatar is busy with other students right now.")
        _starting.add(user_id)
    try:
        return _start_reserved(user_id, user_name, s)
    finally:
        with _rooms_lock:
            _starting.discard(user_id)


def _start_reserved(user_id: uuid.UUID, user_name: str, s) -> dict:
    for old in [r for r in _snapshot() if r.user_id == user_id]:        # one avatar per student
        _runtime.run(_end_async(old, "replaced"), 20)
    name = f"resolveiq-avatar-{uuid.uuid4().hex[:12]}"
    ttl = s.avatar_max_seconds // 60 + 3
    student_identity = f"student:{user_id}"
    room = AvatarRoom(name, user_id, student_identity, lkint.ws_url())
    created_room = False
    try:
        lkint.create_room(name, max_participants=4, empty_timeout=60)
        created_room = True
        agent_token = lkint.make_token(name, AGENT_IDENTITY, "ResolveIQ", role="assistant", ttl_minutes=ttl, kind="agent")
        avatar_token = lkint.make_token(name, AVATAR_IDENTITY, "Assistant", role="assistant", ttl_minutes=ttl, kind="agent",
                                        attributes={ATTR_PUBLISH_ON_BEHALF: AGENT_IDENTITY})
        student_token = lkint.make_token(name, student_identity, user_name, role="student", ttl_minutes=ttl,
                                         can_publish=False, can_publish_data=False)
        _runtime.run(room.connect(agent_token), 25)                      # the agent must be in the room before the worker starts
        try:
            room.session_id = bey.start_session(lkint.ws_url(), avatar_token)["id"]
        except bey.AvatarError as e:
            raise AvatarUnavailable(str(e)) from e
        if not _runtime.run(room.wait_ready(s.avatar_ready_timeout_s), s.avatar_ready_timeout_s + 5):
            raise AvatarUnavailable("The avatar did not start in time.")
        with _rooms_lock:
            _rooms[room.session_id] = room
    except lkint.LiveKitNotConfigured as e:
        raise AvatarUnavailable("LiveKit is not configured.") from e
    except BaseException:
        try:
            if room.session_id:
                bey.end_session(room.session_id)
            _runtime.run(room.close(), 10)
            if created_room:
                lkint.delete_room(name)
        except Exception:  # noqa: BLE001
            pass
        raise
    return {"session_id": room.session_id, "room": name, "url": lkint.ws_url(), "token": student_token, "max_seconds": s.avatar_max_seconds}


def _get(session_id: str, user_id: uuid.UUID) -> AvatarRoom:
    with _rooms_lock:
        room = _rooms.get(session_id)
    if room is None or room.user_id != user_id:
        raise SessionNotFound(session_id)
    return room


def speak(session_id: str, user_id: uuid.UUID, text: str, language: str = "en") -> dict:
    room = _get(session_id, user_id)
    wav = sarvam.synthesize(text, language, sample_rate=RATE)            # may raise SarvamError (safe message)
    try:
        pcm, src_rate = pcm_mod.wav_to_pcm16_mono(wav, RATE)
    except pcm_mod.AudioFormatError as e:
        raise AvatarUnavailable(str(e)) from e
    seconds = pcm_mod.duration_s(pcm)
    if seconds < 0.2:
        raise AvatarUnavailable("There was nothing to say.")
    _runtime.run(room.speak(pcm), 30 + seconds)
    return {"audio_seconds": round(seconds, 2), "source_sample_rate": src_rate, "bytes": len(pcm)}


def interrupt(session_id: str, user_id: uuid.UUID) -> None:
    room = _get(session_id, user_id)
    _runtime.run(room.interrupt(), 10)


def status(session_id: str, user_id: uuid.UUID) -> dict:
    room = _get(session_id, user_id)
    s = get_settings()
    return {"ready": room.avatar_ready(), "speaking": room.speaking(), "segments_sent": room.segments_sent,
            "segments_finished": room.segments_finished, "seconds_left": max(0, int(s.avatar_max_seconds - (time.monotonic() - room.created)))}


def end(session_id: str, user_id: uuid.UUID | None = None, reason: str = "ended") -> bool:
    """True if a session of this student was ended. An unknown id (e.g. after a server restart) is still ended at the provider, best effort."""
    with _rooms_lock:
        room = _rooms.get(session_id)
    if room is None:
        bey.end_session(session_id)
        return False
    if user_id is not None and room.user_id != user_id:
        raise SessionNotFound(session_id)
    _runtime.run(_end_async(room, reason), 25)
    return True


def active_sessions() -> int:
    return len(_snapshot())


def shutdown() -> None:
    """Server stopping: never leave a billed session running."""
    for r in _snapshot():
        try:
            _runtime.run(_end_async(r, "server_shutdown"), 15)
        except Exception:  # noqa: BLE001
            pass
