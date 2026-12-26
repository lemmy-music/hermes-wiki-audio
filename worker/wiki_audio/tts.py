"""LocalAI text-to-speech client (mp3) and mp3 duration probing."""

from __future__ import annotations

import json
import logging
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import httpx

from . import config

log = logging.getLogger(__name__)

FFPROBE = "/usr/bin/ffprobe"


class TTSError(Exception):
    """Raised when LocalAI refuses or fails a synthesis request."""


@dataclass
class SynthResult:
    """Outcome of a guarded synthesis (audio + metrics + attempt count)."""

    audio: bytes
    duration: float
    chars: int
    attempts: int
    suspect: bool

    @property
    def ratio(self) -> float:
        return self.duration / self.chars if self.chars else 0.0


def is_suspicious(duration: float, chars: int) -> bool:
    """True if a synthesised segment looks like a TTS derail.

    Healthy audio is ~0.06 s per character.  The quality model sometimes runs
    into a hard 163.896 s limit (~0.25 s/char) or produces absurdly long audio;
    both are caught here.  Very short chunks are exempt from the ratio test
    because fixed overhead (leading/trailing silence) skews it.
    """
    if duration <= 0:
        return False
    if duration > config.SUSPECT_MAX_DURATION:
        return True
    if chars >= config.SUSPECT_MIN_CHARS and (duration / chars) > config.SUSPECT_RATIO:
        return True
    return False


def synthesize_guarded(
    model: str,
    voice: str | None,
    text: str,
    lang: str | None = None,
    idx: int | None = None,
    max_attempts: int | None = None,
) -> SynthResult:
    """Synthesise ``text`` and retry (same text) while the result looks derailed.

    Up to ``max_attempts`` (default ``config.SYNTH_ATTEMPTS``) requests are made;
    every retry is logged with idx/ratio/attempt.  If the last attempt is still
    suspicious the segment is returned with ``suspect=True`` (the caller stores
    the flag so ``cli repair`` can pick it up later).
    """
    chars = len(text)
    attempts_allowed = max(max_attempts or config.SYNTH_ATTEMPTS, 1)
    result: SynthResult | None = None
    for attempt in range(1, attempts_allowed + 1):
        audio = synthesize(model, voice, text, lang)
        duration = probe_duration(audio)
        suspect = is_suspicious(duration, chars)
        result = SynthResult(audio, duration, chars, attempt, suspect)
        if not suspect:
            return result
        log.warning(
            "segment %s attempt %d/%d derailed: %.3fs audio for %d chars (ratio %.3f)",
            idx if idx is not None else "?", attempt, attempts_allowed, duration, chars,
            result.ratio,
        )
        if attempt < attempts_allowed:
            log.info("segment %s: retrying synthesis (attempt %d/%d)", idx, attempt + 1,
                     attempts_allowed)
    assert result is not None
    log.error(
        "segment %s still suspicious after %d attempts: %.3fs for %d chars (ratio %.3f) "
        "- stored with suspect=true",
        idx if idx is not None else "?", result.attempts, result.duration, chars, result.ratio,
    )
    return result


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
