import asyncio
import json
import os
import stat
import tomllib
from unittest.mock import AsyncMock

import pytest

from sim7600_gateway.addon_config import prepare
from sim7600_gateway.athena.client import AthenaClient
from sim7600_gateway.config import AthenaConfig
from sim7600_gateway.modem.at_channel import AtChannel


def test_addon_reuses_token_and_keeps_zero_volume(tmp_path):
    (tmp_path / "options.json").write_text(json.dumps({"playback_volume": 0}), encoding="utf-8")
    assert prepare(tmp_path)
    token_file = tmp_path / "api_token.txt"
    token = token_file.read_text().strip()
    assert len(token) >= 24
    assert not prepare(tmp_path)
    assert token_file.read_text().strip() == token
    config_path = tmp_path / "config.toml"
    config = tomllib.loads(config_path.read_text(encoding="utf-8"))
    assert config["bridge"]["api_token"] == token
    assert config["audio_bridge"]["playback_volume"] == 0
    if os.name == "posix":
        assert stat.S_IMODE(token_file.stat().st_mode) == 0o600
        assert stat.S_IMODE(config_path.stat().st_mode) == 0o600


@pytest.mark.parametrize("sms", [False, True])
def test_interrupted_serial_write_releases_pending_request(sms):
    async def run():
        writing = asyncio.Event()
        transport = AsyncMock()

        async def write(data):
            writing.set()
            await asyncio.Event().wait()

        transport.write.side_effect = write
        channel = AtChannel(transport)
        channel._connected = True
        operation = channel.send_sms_pdu("0011", 1) if sms else channel.command("AT")
        task = asyncio.create_task(operation)
        await asyncio.wait_for(writing.wait(), timeout=1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert channel._pending is None
        assert not channel.connected

    asyncio.run(run())


def test_client_start_reuses_live_runner(tmp_path, monkeypatch):
    async def run():
        config = AthenaConfig(enabled=True, url="ws://127.0.0.1:8000")
        client = AthenaClient(config, tmp_path, AsyncMock())

        async def runner():
            await asyncio.Event().wait()

        monkeypatch.setattr(client, "_run", runner)
        await client.start()
        first = client._task
        try:
            await client.start()
            assert client._task is first
        finally:
            await client.stop()

    asyncio.run(run())
