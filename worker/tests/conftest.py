"""Shared pytest fixtures (stored Wikipedia HTML, no network needed)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def kaffee_html() -> str:
    return (FIXTURES / "kaffee.html").read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def kaffee_meta() -> dict:
    return json.loads((FIXTURES / "kaffee.json").read_text(encoding="utf-8"))
