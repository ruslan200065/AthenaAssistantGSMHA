"""Build the HA add-on configuration and keep its generated credentials stable."""

from __future__ import annotations

import json
import os
import secrets
import tempfile
from pathlib import Path


def q(value: object) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def flag(value: object) -> str:
    return "true" if value else "false"


def _write_private(path: Path, text: str) -> None:
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(text)
            file.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def prepare(data_dir: Path) -> bool:
    options_path = data_dir / "options.json"
    options = json.loads(options_path.read_text("utf-8-sig")) if options_path.exists() else {}
    token_path = data_dir / "api_token.txt"
    generated = False
    numbers = [
        item.strip()
        for item in str(options.get("allowed_numbers") or "").replace(";", ",").split(",")
        if item.strip()
    ]

    api_token = str(options.get("api_token") or "").strip()
    if not api_token or api_token == "change-me-please":
        try:
            api_token = token_path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            pass
        if not api_token or api_token == "change-me-please":
            api_token = secrets.token_urlsafe(24)
            generated = True
    _write_private(token_path, api_token + "\n")

    volume = options.get("playback_volume")
    config = f"""
    [bridge]
    name = "GSM-шлюз SIM7600"
    host = "0.0.0.0"
    port = 8099
    api_token = {q(api_token)}
    log_level = {q(options.get("log_level") or "INFO")}
    state_dir = {q(data_dir)}

    [athena]
    enabled = {flag(options.get("athena_enabled", True))}
    url = {q(options.get("athena_url") or "")}
    token = {q(options.get("athena_token") or "")}
    room_hint = ""
    heartbeat_seconds = 20
    verify_tls = {flag(options.get("athena_verify_tls", True))}

    [modem]
    enabled = true
    port = {q(options.get("modem_port") or "/dev/ttyUSB2")}
    baudrate = 115200
    mock = {flag(options.get("modem_mock", False))}
    unknown_callers = {q(options.get("unknown_callers") or "notify")}
    allowed_numbers = {json.dumps(numbers, ensure_ascii=False)}
    bridge_room = {q(options.get("bridge_room") or "")}
    auto_answer = false


    [audio_bridge]
    enabled = {flag(options.get("audio_enabled", True))}
    pcm_port = {q(options.get("pcm_port") or "/dev/ttyUSB4")}
    pcm_baudrate = 115200
    audio_transport = "auto"
    playback_volume = {50 if volume is None else int(volume)}
    capture_device = {q(options.get("audio_device") or "auto")}
    playback_device = {q(options.get("audio_device") or "auto")}
    sample_rate = 16000
    chunk_ms = 20
    hold_before_bridge = false
    """

    _write_private(data_dir / "config.toml", config)
    return generated


if __name__ == "__main__":
    if prepare(Path("/data")):
        print("API token saved to /data/api_token.txt")
