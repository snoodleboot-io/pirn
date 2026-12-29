"""C12 (PIR-872): Celery task and result bodies are verified before they are unpickled.

The broker and result backend are shared services; whoever can write to them
could otherwise hand every worker (and the driver) a pickle to load.
"""

from __future__ import annotations

import logging
import pickle
from collections.abc import Callable
from typing import Any

import pytest

from pirn.backends.signer import Signer
from pirn.engine.dispatchers.celery_dispatcher import CeleryDispatcher
from pirn.engine.dispatchers.signed_celery_serializer import SignedCelerySerializer
from pirn.exceptions.data_integrity_error import DataIntegrityError

_unpickled: list[str] = []


def _record(tag: str) -> str:
    """Called by unpickling a ``_Detonator``: proof that ``pickle.loads`` ran."""
    _unpickled.append(tag)
    return tag


class _Detonator:
    def __reduce__(self) -> tuple[Callable[[str], str], tuple[str]]:
        return (_record, ("detonated",))


class _FakeCeleryApp:
    def __init__(self) -> None:
        self.conf: dict[str, Any] = {}
        self.task_handlers: dict[str, Any] = {}

    def task(self, name: str = "") -> Callable[[Any], Any]:
        def decorator(fn: Any) -> Any:
            self.task_handlers[name] = fn
            return fn

        return decorator


@pytest.fixture(autouse=True)
def _reset_record() -> None:
    _unpickled.clear()


@pytest.fixture
def serializer() -> SignedCelerySerializer:
    return SignedCelerySerializer(Signer.test_signer())


def test_a_signed_body_round_trips(serializer: SignedCelerySerializer) -> None:
    body = ((1, "two"), {"three": 3.0}, {})
    assert serializer.decode(serializer.encode(body)) == body


def test_the_detonator_is_live_when_legitimately_signed(
    serializer: SignedCelerySerializer,
) -> None:
    serializer.decode(serializer.encode(_Detonator()))
    assert _unpickled == ["detonated"]


def test_a_tampered_body_is_rejected_before_unpickling(
    serializer: SignedCelerySerializer,
) -> None:
    signed = serializer.encode({"a": 1})
    with pytest.raises(DataIntegrityError, match="signature check failed"):
        serializer.decode(signed[:32] + pickle.dumps(_Detonator(), protocol=5))
    assert _unpickled == []


def test_an_unsigned_pickle_is_rejected_before_unpickling(
    serializer: SignedCelerySerializer,
) -> None:
    with pytest.raises(DataIntegrityError, match="refusing to unpickle"):
        serializer.decode(pickle.dumps(_Detonator(), protocol=5))
    assert _unpickled == []


def test_a_body_signed_with_another_key_is_rejected(serializer: SignedCelerySerializer) -> None:
    other = SignedCelerySerializer(Signer(b"k" * 32))
    with pytest.raises(DataIntegrityError):
        serializer.decode(other.encode(_Detonator()))
    assert _unpickled == []


def test_the_serializer_name_is_unique_to_the_key(serializer: SignedCelerySerializer) -> None:
    other = SignedCelerySerializer(Signer(b"k" * 32))
    assert serializer.name != other.name
    assert serializer.content_type != other.content_type


def test_a_swapped_content_type_is_refused_by_kombu(serializer: SignedCelerySerializer) -> None:
    # The content-type header chooses kombu's decoder; the accept list the
    # serializer installs is what stops a message claiming to be plain pickle.
    serialization = pytest.importorskip("kombu.serialization")
    exceptions = pytest.importorskip("kombu.exceptions")
    app = _FakeCeleryApp()
    serializer.install(app)  # pyright: ignore[reportArgumentType]  # fake stands in for the real app
    # Celery maps the configured names to content types the same way.
    accept = serialization.prepare_accept_content(app.conf["accept_content"])
    with pytest.raises(exceptions.ContentDisallowed):
        serialization.loads(
            pickle.dumps(_Detonator(), protocol=5),
            "application/x-python-serialize",
            "binary",
            accept=accept,
        )
    assert _unpickled == []
    content_type, encoding, payload = serialization.dumps({"a": 1}, serializer=serializer.name)
    assert content_type == serializer.content_type
    assert serialization.loads(payload, content_type, encoding, accept=accept) == {"a": 1}


def test_install_makes_the_app_send_and_accept_only_signed_pickle(
    serializer: SignedCelerySerializer,
) -> None:
    pytest.importorskip("kombu")
    app = _FakeCeleryApp()
    serializer.install(app)  # pyright: ignore[reportArgumentType]  # fake stands in for the real app
    assert app.conf == {
        "task_serializer": serializer.name,
        "result_serializer": serializer.name,
        "accept_content": [serializer.name],
        "result_accept_content": [serializer.name],
    }


def test_the_dispatcher_and_the_worker_install_the_signed_serializer() -> None:
    pytest.importorskip("kombu")
    driver, worker = _FakeCeleryApp(), _FakeCeleryApp()
    CeleryDispatcher(app=driver, signer=Signer.test_signer())  # pyright: ignore[reportArgumentType]  # fake stands in for the real app
    CeleryDispatcher.register_worker_task(worker, signer=Signer.test_signer())  # pyright: ignore[reportArgumentType]  # fake stands in for the real app
    expected = SignedCelerySerializer(Signer.test_signer()).name
    assert driver.conf["accept_content"] == worker.conf["accept_content"] == [expected]
    assert "pirn.run_knot" in worker.task_handlers


def test_the_dispatcher_refuses_to_run_unsigned() -> None:
    with pytest.raises(ValueError, match="remote-code-execution sink"):
        CeleryDispatcher(app=_FakeCeleryApp())  # pyright: ignore[reportArgumentType]  # fake stands in for the real app
    with pytest.raises(ValueError, match="remote-code-execution sink"):
        CeleryDispatcher.register_worker_task(_FakeCeleryApp())  # pyright: ignore[reportArgumentType]  # fake stands in for the real app


def test_allow_unsigned_uses_plain_pickle_and_logs_the_rce_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = _FakeCeleryApp()
    with caplog.at_level(logging.WARNING, logger="pirn.backends.signing_requirement"):
        CeleryDispatcher(app=app, allow_unsigned=True)  # pyright: ignore[reportArgumentType]  # fake stands in for the real app
    assert app.conf["accept_content"] == ["pickle"]
    assert any("remote-code-execution sink" in record.getMessage() for record in caplog.records)
