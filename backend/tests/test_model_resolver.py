"""
Tests for choosing the language model: request, then Admin setting, then LLM_MODEL, then first listed
"""
import asyncio
from types import SimpleNamespace
from typing import Iterator, Optional

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app import models_settings, utils
from app.utils import choose_llm_model, get_saved_llm_model, resolve_llm_model

LISTED = ["translategemma:4b", "nvidia/nemotron-3.5-super-vl-120b-a12b", "qwen3-vl-4b"]
ADMIN = "nvidia/nemotron-3.5-super-vl-120b-a12b"


@pytest.fixture
def db() -> Iterator[Session]:
    """In-memory database holding only the system_settings table."""
    engine = create_engine("sqlite://")
    models_settings.SystemSetting.__table__.create(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()


def save_setting(db: Session, key: str, value: str) -> None:
    db.add(models_settings.SystemSetting(key=key, value=value, is_secret=False))
    db.commit()


def test_request_wins_over_everything() -> None:
    assert choose_llm_model("qwen3-vl-4b", ADMIN, "env-model", LISTED) == ("qwen3-vl-4b", "request")


def test_admin_setting_wins_over_env_and_list() -> None:
    assert choose_llm_model(None, ADMIN, "env-model", LISTED) == (ADMIN, "admin setting")


def test_env_wins_over_list() -> None:
    assert choose_llm_model(None, None, "env-model", LISTED) == ("env-model", "LLM_MODEL")


def test_first_listed_is_last_resort() -> None:
    assert choose_llm_model(None, None, "", LISTED) == ("translategemma:4b", "first listed")


def test_blank_values_are_skipped() -> None:
    assert choose_llm_model("  ", "", None, LISTED) == ("translategemma:4b", "first listed")


def test_nothing_configured_and_nothing_listed() -> None:
    assert choose_llm_model(None, None, None, []) == (None, "none")


def test_saved_llm_model_is_read(db: Session) -> None:
    assert get_saved_llm_model(db) is None
    save_setting(db, "llm_model", ADMIN)
    assert get_saved_llm_model(db) == ADMIN


def run_resolve(
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    requested: Optional[str],
    env_model: str = "",
) -> tuple[Optional[str], int]:
    """Run resolve_llm_model with a fake model list; return the model and how often the list was fetched."""
    calls = {"count": 0}

    async def fake_available(*_args: object, **_kwargs: object) -> list[str]:
        calls["count"] += 1
        return LISTED

    monkeypatch.setattr(utils, "get_available_models", fake_available)
    monkeypatch.setattr(utils, "get_settings", lambda: SimpleNamespace(LLM_MODEL=env_model))
    model = asyncio.run(resolve_llm_model(db, "http://litellm:4000/v1", "key", False, requested))
    return model, calls["count"]


def test_resolve_uses_admin_setting_without_listing(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    save_setting(db, "llm_model", ADMIN)
    assert run_resolve(db, monkeypatch, None, env_model="env-model") == (ADMIN, 0)


def test_resolve_prefers_request(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    save_setting(db, "llm_model", ADMIN)
    assert run_resolve(db, monkeypatch, "qwen3-vl-4b") == ("qwen3-vl-4b", 0)


def test_resolve_falls_back_to_env(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    assert run_resolve(db, monkeypatch, None, env_model="env-model") == ("env-model", 0)


def test_resolve_falls_back_to_first_listed(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    assert run_resolve(db, monkeypatch, None) == ("translategemma:4b", 1)
