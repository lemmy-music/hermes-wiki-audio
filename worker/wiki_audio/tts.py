"""LocalAI text-to-speech client (mp3) and mp3 duration probing."""

from __future__ import annotations

import json
import logging
import subprocess
import tempfile
from pathlib import Path

import httpx

from . import config

log = logging.getLogger(__name__)

FFPROBE = "/usr/bin/ffprobe"


class TTSError(Exception):
    """Raised when LocalAI refuses or fails a synthesis request."""


def synthesize(
    model: str,
    voice: str | None,
    text: str,
    lang: str | None = None,
    timeout: float | None = None,
) -> bytes:
    """POST one chunk to LocalAI and return the mp3 bytes.

    LocalAI is CPU-only, so callers must issue requests sequentially.
    """
    payload: dict[str, str] = {
        "model": model,
        "input": text,
        "response_format": "mp3",
    }
    if voice:
        payload["voice"] = voice
    if lang:
        payload["language"] = lang

    headers = {"Authorization": f"Bearer {config.LOCALAI_API_KEY}"}
    url = f"{config.LOCALAI_URL}/v1/audio/speech"
    try:
        with httpx.Client(timeout=timeout or config.TTS_TIMEOUT) as client:
            resp = client.post(url, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        raise TTSError(f"request to {url} failed: {exc}") from exc

    if resp.status_code != 200:
        raise TTSError(_error_message(resp))
    content = resp.content
    if not content:
        raise TTSError("empty audio response")
    return content


def _error_message(resp: httpx.Response) -> str:
    detail = ""
    try:
        body = resp.json()
        err = body.get("error")
        if isinstance(err, dict):
            detail = err.get("message") or json.dumps(err)
        elif err:
            detail = str(err)
        else:
            detail = json.dumps(body)[:300]
    except ValueError:
        detail = resp.text[:300]
    return f"HTTP {resp.status_code}: {detail}"


def probe_duration(mp3_bytes: bytes) -> float:
    """Return the duration of an mp3 in seconds (0.0 if unknown)."""
    if not mp3_bytes:
        return 0.0
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
        tmp.write(mp3_bytes)
        tmp_path = Path(tmp.name)
    try:
        candidates = [
            ["-show_entries", "format=duration", "-of", "csv=p=0"],
            ["-show_entries", "stream=duration", "-of", "csv=p=0", "-select_streams", "a:0"],
        ]
        for args in candidates:
            proc = subprocess.run(
                [FFPROBE, "-v", "error", *args, str(tmp_path)],
                capture_output=True, text=True,
            )
            if proc.returncode != 0:
                continue
            for line in proc.stdout.splitlines():
                line = line.strip()
                if not line or line == "N/A":
                    continue
                try:
                    value = float(line)
                except ValueError:
                    continue
                if value > 0:
                    return value
        log.warning("ffprobe could not determine duration for %d bytes", len(mp3_bytes))
        return 0.0
    finally:
        tmp_path.unlink(missing_ok=True)
