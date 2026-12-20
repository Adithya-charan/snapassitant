"""Real LiveKit Cloud test: create room, mint tokens, connect a 'student' and an 'agent', delete room.
Skipped (not faked) when credentials are absent."""
import asyncio
import uuid

import jwt
import pytest

from app.config import get_settings
from app.integrations import livekit as lkint

s = get_settings()
pytestmark = pytest.mark.skipif(not (s.livekit_url and s.livekit_api_key and s.livekit_api_secret), reason="LiveKit not configured")


def test_token_claims_are_scoped_and_short_lived():
    room = f"resolveiq-test-{uuid.uuid4().hex[:6]}"
    tok = lkint.make_token(room, "student:abc", "Stu", role="student")
    claims = jwt.decode(tok, s.livekit_api_secret, algorithms=["HS256"])
    assert claims["sub"] == "student:abc"
    assert claims["video"]["room"] == room and claims["video"]["roomJoin"] is True
    assert not claims["video"].get("roomAdmin")
    assert 0 < claims["exp"] - claims["nbf"] <= 600
    agent = jwt.decode(lkint.make_token(room, "agent:x", "Ag", role="agent"), s.livekit_api_secret, algorithms=["HS256"])
    assert agent["video"]["roomAdmin"] is True


def test_two_participants_join_real_room():
    from livekit import rtc

    room_name = f"resolveiq-test-{uuid.uuid4().hex[:8]}"
    lkint.create_room(room_name)

    async def scenario():
        student, agent = rtc.Room(), rtc.Room()
        await student.connect(lkint.ws_url(), lkint.make_token(room_name, "student:t1", "Test Student", role="student"))
        await agent.connect(lkint.ws_url(), lkint.make_token(room_name, "agent:t1", "Test Agent", role="agent"))
        got = asyncio.Event()
        received = []

        @agent.on("data_received")
        def _on(d: rtc.DataPacket):
            received.append(d.data)
            got.set()

        await asyncio.sleep(2)
        seen_by_agent = {p.identity for p in agent.remote_participants.values()}
        seen_by_student = {p.identity for p in student.remote_participants.values()}
        await student.local_participant.publish_data(b"hello agent")
        await asyncio.wait_for(got.wait(), 10)
        await student.disconnect()
        await agent.disconnect()
        return seen_by_agent, seen_by_student, received

    try:
        by_agent, by_student, received = asyncio.run(scenario())
        assert by_agent == {"student:t1"} and by_student == {"agent:t1"}
        assert received == [b"hello agent"]
    finally:
        lkint.delete_room(room_name)
