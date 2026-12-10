"""Runtime failure boundaries that need no live services."""

from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from backend.config import Settings


@pytest.mark.parametrize("value", [0, -1, 30001])
def test_database_timeout_is_bounded(value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, mongo_timeout_ms=value)


def test_readiness_hides_database_failure_and_liveness_stays_available(monkeypatch):
    import main

    failed = Mock()
    failed.admin.command.side_effect = RuntimeError("private database connection details")
    monkeypatch.setattr(main, "client", failed)
    response = main.readiness()
    assert response.status_code == 503
    assert response.body == b'{"status":"unavailable"}'
    assert main.health() == {"status": "ok"}


def test_password_verification_rejects_oversize_and_malformed_hash():
    from backend.utils.passwords import hash_password, verify_password

    encoded = hash_password("correct-password")
    assert verify_password("correct-password", encoded)
    assert not verify_password("wrong-password", encoded)
    assert not verify_password("x" * 73, encoded)
    assert not verify_password("\U0001f600" * 19, encoded)
    assert not verify_password("correct-password", "malformed-hash")
    assert not verify_password("correct-password", None)


def test_lifespan_closes_client_when_index_creation_fails(monkeypatch):
    import asyncio

    import main

    database = Mock()
    monkeypatch.setattr(main, "client", database)
    monkeypatch.setattr(main, "ensure_indexes", Mock(side_effect=RuntimeError("unavailable")))

    async def start():
        async with main.lifespan(main.app):
            pytest.fail("Startup must fail before serving requests")

    with pytest.raises(RuntimeError, match="unavailable"):
        asyncio.run(start())
    database.close.assert_called_once()


def test_instrumented_router_lifespan_starts_and_closes_client(monkeypatch):
    import asyncio

    import main

    database = Mock()
    indexes = Mock()
    monkeypatch.setattr(main, "client", database)
    monkeypatch.setattr(main, "ensure_indexes", indexes)

    async def start():
        # The complete FastAPI router catches instrumentation compatibility issues
        # that calling only our own lifespan function would miss.
        async with main.app.router.lifespan_context(main.app):
            indexes.assert_called_once()
            database.close.assert_not_called()

    asyncio.run(start())
    database.close.assert_called_once()
