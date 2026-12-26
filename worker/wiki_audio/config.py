"""Configuration for the wiki-audio worker.

Values are read from the repository-root ``.env`` file with a tiny built-in
parser (no python-dotenv dependency).  Real environment variables always win,
so the worker can be configured from a container/scheduler without a file.
"""

from __future__ import annotations

import os
from pathlib import Path

# worker/wiki_audio/config.py -> repo root is two levels up from worker/
REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = REPO_ROOT / ".env"


def _parse_env_file(path: Path) -> dict[str, str]:
    """Parse a simple KEY=VALUE dotenv file (comments/blank lines ignored)."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        # Strip optional surrounding quotes.
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            values[key] = value
    return values


_FILE_ENV = _parse_env_file(ENV_FILE)


def get(name: str, default: str = "") -> str:
    """Return a setting: environment variable first, then .env, then default."""
    if name in os.environ and os.environ[name] != "":
        return os.environ[name]
    return _FILE_ENV.get(name, default)


def get_int(name: str, default: int) -> int:
    try:
        return int(get(name, str(default)))
    except ValueError:
        return default


def get_float(name: str, default: float) -> float:
    try:
        return float(get(name, str(default)))
    except ValueError:
        return default


# --- PocketBase -------------------------------------------------------------
PB_URL = get("PB_URL", "http://192.168.2.10:8090").rstrip("/")
PB_ADMIN_EMAIL = get("PB_ADMIN_EMAIL", "")
PB_ADMIN_PASSWORD = get("PB_ADMIN_PASSWORD", "")

# --- LocalAI TTS ------------------------------------------------------------
LOCALAI_URL = get("LOCALAI_URL", "http://192.168.2.10:8081").rstrip("/")
LOCALAI_API_KEY = get("LOCALAI_API_KEY", "")

# --- Worker behaviour -------------------------------------------------------
POLL_INTERVAL = get_float("POLL_INTERVAL", 3.0)
MAX_CHARS = get_int("MAX_CHARS", 120000)
DEFAULT_VOICE = get("DEFAULT_VOICE", "qualitaet")

# TTS request timeout: LocalAI is CPU-only, a full batch can take minutes.
TTS_TIMEOUT = get_float("TTS_TIMEOUT", 900.0)
# Max characters per synthesised segment.
CHUNK_CHARS = get_int("CHUNK_CHARS", 700)
# Lease duration for a claimed render job.
LEASE_MINUTES = get_int("LEASE_MINUTES", 10)
# Backoff before a failed render is picked up again (status back to "queued").
RETRY_DELAY = get_int("RETRY_DELAY", 60)
# How often the segment counter is flushed to PocketBase.
PROGRESS_EVERY = get_int("PROGRESS_EVERY", 5)
# Attempts before a render is marked "failed" instead of re-queued.
MAX_ATTEMPTS = get_int("MAX_ATTEMPTS", 3)

# --- TTS derail guard -------------------------------------------------------
# The quality model occasionally derails and runs into a hard limit of
# ~163.9 s of audio for a single ~650 char chunk (ratio ~0.25 instead of the
# normal ~0.062).  Anything above these thresholds is re-synthesised.
SUSPECT_RATIO = get_float("SUSPECT_RATIO", 0.11)
SUSPECT_MAX_DURATION = get_float("SUSPECT_MAX_DURATION", 120.0)
SUSPECT_MIN_CHARS = get_int("SUSPECT_MIN_CHARS", 80)
# Total synthesis attempts per segment (1 + 2 retries) before giving up.
SYNTH_ATTEMPTS = get_int("SYNTH_ATTEMPTS", 3)

# Voice presets: "voice" is only sent when the model supports it.
PRESETS: dict[str, dict[str, str]] = {
    "qualitaet": {
        "model": "qwen3-tts-cpp-1.7b-base-q4",
        "voice": "localai://voice-profiles/d03d5029-72eb-42c7-b6f2-eb466fefa306",
    },
    "schnell": {
        "model": "vits-piper-de_DE-thorsten-sherpa",
    },
}
