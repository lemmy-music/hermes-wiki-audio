"""Tests for the TTS derail guard (duration/chars ratio) and its retry logic."""

from __future__ import annotations

import pytest

from wiki_audio import cli, config, tts

# The real derail observed on the "Mongolei" render: exactly 163.896 s.
DERAIL_SECONDS = 163.896


# --------------------------------------------------------------------------- #
# is_suspicious
# --------------------------------------------------------------------------- #
def test_healthy_segment_is_not_suspicious():
    # 650 chars -> ~40 s audio (ratio ~0.062) is normal
    assert tts.is_suspicious(40.3, 650) is False
    assert tts.is_suspicious(36.0, 620) is False


def test_hard_limit_derail_is_suspicious():
    assert tts.is_suspicious(DERAIL_SECONDS, 664) is True
    assert tts.is_suspicious(DERAIL_SECONDS, 644) is True
    assert tts.is_suspicious(DERAIL_SECONDS, 673) is True


def test_ratio_threshold():
    # ratio 0.11 is the boundary: 660 chars -> 72.6 s
    assert tts.is_suspicious(660 * 0.10, 660) is False
    assert tts.is_suspicious(660 * 0.12, 660) is True
    assert tts.is_suspicious(73.0, 660) is True


def test_long_duration_is_suspicious_even_for_short_text():
    # 121 s of audio for 60 chars can never be right
    assert tts.is_suspicious(121.0, 60) is True
    assert tts.is_suspicious(config.SUSPECT_MAX_DURATION + 0.1, 10) is True


def test_short_chunks_are_exempt_from_ratio():
    # 50 chars, 7 s -> ratio 0.14, but fixed overhead dominates small chunks
    assert tts.is_suspicious(7.0, 50) is False
    assert tts.is_suspicious(9.0, config.SUSPECT_MIN_CHARS - 1) is False


def test_unknown_duration_is_not_suspicious():
    assert tts.is_suspicious(0.0, 650) is False
    assert tts.is_suspicious(0.0, 0) is False


# --------------------------------------------------------------------------- #
# synthesize_guarded (network mocked)
# --------------------------------------------------------------------------- #
class _FakeSynth:
    """Replays a list of durations, recording every call."""

    def __init__(self, monkeypatch, durations: list[float]):
        self.durations = list(durations)
        self.calls: list[str] = []
        monkeypatch.setattr(tts, "synthesize", self.synthesize)
        monkeypatch.setattr(tts, "probe_duration", self.probe_duration)

    def synthesize(self, model, voice, text, lang=None, timeout=None):  # noqa: ANN001
        self.calls.append(text)
        return b"mp3-bytes"

    def probe_duration(self, audio: bytes) -> float:  # noqa: ANN001
        return self.durations[len(self.calls) - 1]


def test_guarded_synthesis_no_retry_when_healthy(monkeypatch):
    fake = _FakeSynth(monkeypatch, [38.5])
    result = tts.synthesize_guarded("m", "v", "x" * 640, "de", idx=5)
    assert len(fake.calls) == 1
    assert result.attempts == 1
    assert result.suspect is False
    assert result.duration == pytest.approx(38.5)
    assert result.ratio == pytest.approx(38.5 / 640)


def test_guarded_synthesis_retries_until_it_recovers(monkeypatch):
    fake = _FakeSynth(monkeypatch, [DERAIL_SECONDS, 40.2])
    result = tts.synthesize_guarded("m", "v", "y" * 660, "de", idx=50)
    assert len(fake.calls) == 2
    # same text is retried, never a truncated variant
    assert set(fake.calls) == {"y" * 660}
    assert result.attempts == 2
    assert result.suspect is False
    assert result.duration == pytest.approx(40.2)


def test_guarded_synthesis_flags_after_max_attempts(monkeypatch):
    fake = _FakeSynth(monkeypatch, [DERAIL_SECONDS] * config.SYNTH_ATTEMPTS)
    result = tts.synthesize_guarded("m", "v", "z" * 670, "de", idx=77)
    assert len(fake.calls) == config.SYNTH_ATTEMPTS  # 1 + 2 retries
    assert result.attempts == config.SYNTH_ATTEMPTS
    assert result.suspect is True
    assert result.duration == pytest.approx(DERAIL_SECONDS)
    assert result.audio == b"mp3-bytes"


def test_guarded_synthesis_accepts_explicit_attempt_budget(monkeypatch):
    fake = _FakeSynth(monkeypatch, [DERAIL_SECONDS, DERAIL_SECONDS])
    result = tts.synthesize_guarded("m", "v", "q" * 600, None, idx=None, max_attempts=2)
    assert len(fake.calls) == 2
    assert result.attempts == 2 and result.suspect is True


# --------------------------------------------------------------------------- #
# repair selection logic
# --------------------------------------------------------------------------- #
def test_needs_repair_uses_flag_and_ratio():
    flagged = {"idx": 0, "chars": 650, "duration_sec": 40.0, "suspect": True}
    healthy = {"idx": 1, "chars": 650, "duration_sec": 40.0, "suspect": False}
    derailed = {"idx": 2, "chars": 664, "duration_sec": DERAIL_SECONDS}
    no_flag_field = {"idx": 3, "chars": 650, "duration_sec": 40.0}
    assert cli.needs_repair(flagged) is True
    assert cli.needs_repair(healthy) is False
    assert cli.needs_repair(derailed) is True
    assert cli.needs_repair(no_flag_field) is False


def test_needs_repair_handles_missing_fields():
    assert cli.needs_repair({"idx": 4, "text": "kurz"}) is False
    assert cli.needs_repair({"idx": 5, "text": "x" * 700, "duration_sec": 0}) is False
