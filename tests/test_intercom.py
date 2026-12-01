import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from sim7600_gateway import bridge
from sim7600_gateway.config import Config


def _gateway(tmp_path, monkeypatch):
    config = Config()
    config.bridge.state_dir = str(tmp_path)
    gateway = bridge.GatewayBridge(config)
    gateway.modem.snapshot.call_active = True
    gateway.modem.snapshot.caller = "+79990000000"
    gateway.athena._connected = True
    monkeypatch.setattr(gateway, "_audio_available", AsyncMock(return_value=True))
    monkeypatch.setattr(gateway.athena, "send_event", AsyncMock(return_value=True))
    monkeypatch.setattr(gateway.athena, "send_frame", AsyncMock(return_value=True))
    monkeypatch.setattr(gateway.modem, "answer", AsyncMock())
    monkeypatch.setattr(gateway.modem, "hangup", AsyncMock())
    monkeypatch.setattr(gateway, "_start_voice_call", AsyncMock(return_value=True))
    return gateway


def test_transfer_active_line_releases_voice_before_pcm_and_handles_hangup(tmp_path, monkeypatch):
    async def run():
        gateway = _gateway(tmp_path, monkeypatch)
        media = []

        async def close_voice():
            media.append("voice.stop")

        async def start_bridge_audio():
            media.append("bridge.start")
            return True

        gateway._stop_voice_call = close_voice
        gateway.audio = SimpleNamespace(
            active=False,
            start=start_bridge_audio,
            stop=AsyncMock(),
            feed=AsyncMock(),
        )
        gateway.athena.send_binary = AsyncMock()
        try:
            status = await gateway._on_command({
                "kind": "call", "payload": {"action": "bridge", "bridge_endpoint_id": 8}
            })
            assert status == {"status": "done", "mode": "bridge"}
            gateway.modem.answer.assert_not_awaited()
            gateway.athena.send_event.assert_awaited_once_with({
                "type": "call.bridge", "target_endpoint_id": 8, "call_number": "+79990000000"
            })
            assert media == []
            await gateway.athena._handle_message({"type": "intercom.ringing", "mode": "bridge", "session_id": 4})
            await gateway.athena._handle_message({"type": "event.ack", "event": "call.bridge"})
            assert gateway._bridge_timeout_task is not None
            await gateway.athena._handle_message({"type": "intercom.active", "session_id": 4})
            assert media == ["voice.stop", "bridge.start"]
            assert gateway._bridge_timeout_task is None
            assert not gateway._bridge_pending

            pcm = b"\x00\x01" * 320
            await gateway._on_audio_capture(pcm)
            await gateway._on_core_audio(pcm)
            gateway.athena.send_binary.assert_awaited_once_with(pcm)
            gateway.audio.feed.assert_awaited_once_with(pcm)

            await gateway.athena._handle_message({"type": "intercom.ended", "session_id": 3, "reason": "hangup"})
            gateway.audio.stop.assert_not_awaited()
            await gateway.athena._handle_message({"type": "intercom.ended", "session_id": 4, "reason": "hangup"})
            gateway.modem.hangup.assert_awaited_once()
            gateway.audio.stop.assert_awaited_once()
            assert gateway._intercom_session is None
        finally:
            gateway._cancel_bridge_timeout()

    asyncio.run(run())


def test_bridge_errors_reach_the_gateway_and_only_abort_its_pending_bridge(tmp_path, monkeypatch):
    async def run():
        gateway = _gateway(tmp_path, monkeypatch)
        try:
            assert (await gateway.start_bridge(endpoint_id=8))["ok"]
            await gateway.athena._handle_message({"type": "error", "code": "unrelated"})
            assert gateway._bridge_pending
            await gateway.athena._handle_message({"type": "error", "code": "bridge_target_not_found"})
            assert not gateway._bridge_pending
            assert gateway._bridge_timeout_task is None
            gateway._start_voice_call.assert_awaited_once()
            gateway.modem.hangup.assert_not_awaited()
        finally:
            gateway._cancel_bridge_timeout()

    asyncio.run(run())


def test_bridge_timeout_falls_back_after_core_ringing(tmp_path, monkeypatch):
    async def run():
        gateway = _gateway(tmp_path, monkeypatch)
        monkeypatch.setattr(bridge, "BRIDGE_CONFIRM_TIMEOUT", 0.01)
        try:
            assert (await gateway.start_bridge(endpoint_id=8))["ok"]
            await gateway.athena._handle_message({"type": "intercom.ringing", "mode": "bridge", "session_id": 4})
            await asyncio.wait_for(gateway._bridge_timeout_task, timeout=1)
            gateway.athena.send_frame.assert_awaited_once_with({
                "type": "intercom.end", "session_id": 4, "reason": "error"
            })
            gateway._start_voice_call.assert_awaited_once()
            assert gateway._intercom_session is None
        finally:
            gateway._cancel_bridge_timeout()

    asyncio.run(run())


def test_bridge_releases_media_and_cellular_line_when_core_disconnects(tmp_path, monkeypatch):
    async def run():
        gateway = _gateway(tmp_path, monkeypatch)
        gateway._intercom_session = 4
        gateway.athena._connected = False
        monkeypatch.setattr(gateway.audio, "stop", AsyncMock())
        await gateway.athena._on_disconnect()
        gateway.audio.stop.assert_awaited_once()
        gateway.modem.hangup.assert_awaited_once()
        assert gateway._intercom_session is None

    asyncio.run(run())
