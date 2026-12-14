"""``CredentialShapeRedactor`` — find and redact the JSON a leaked ``CredentialRef`` left.

Before PIR-878 every persistent history wrote a ``CredentialRef`` that sat in an
open field (``RunResult.outputs``, ``KnotLineage.extra``, a ``StatusEvent``'s
``extra``, a user model's ``Any`` field, a plain dataclass) by expanding the
frozen dataclass field by field. Reproduced on the last commit before the fix
(``17b3cad1``), all three backends wrote the same shape::

    SQLite   (json.dumps of model_dump + dataclasses.asdict)  {"secret": "sk-..."}
    DuckDB   (model_dump_json)                                {"secret":"sk-..."}
    Postgres (model_dump_json into JSONB)                     {"secret": "sk-..."}

A ``CredentialRef`` in a field *typed* ``CredentialRef`` was always written as its
audit view (``"<CredentialRef:redacted>"``) and needs nothing.
"""

from __future__ import annotations

import json
import re
from typing import Any, ClassVar

from pirn.backends.base.run_record_json import RunRecordJson
from pirn.core.shape_guard import ShapeGuard
from pirn.security.credential_ref import CredentialRef


class CredentialShapeRedactor:
    """Rewrite every leaked ``CredentialRef`` in a parsed JSON document.

    **The heuristic.** A raw JSON object cannot be told apart from a credential
    with certainty, so the match is deliberately narrow: an object whose *only*
    key is ``"secret"`` and whose value is a string. That is exactly what
    ``CredentialRef`` (a dataclass with the single field ``secret: str``) was
    expanded to, and nothing pirn itself writes into a ``RunResult`` or
    ``KnotLineage`` row has that shape. It can match a user's own dict or model
    that is literally ``{"secret": "<str>"}`` — which is a secret by name, so
    redacting it is the conservative outcome. An object with any other key, a
    non-string ``secret``, or a ``"secret"`` key beside other keys is left
    alone. Every match is reported by its JSON path, so a dry run can be
    reviewed before anything is written.

    **The replacement** is what ``RunRecordJson`` writes for a ``CredentialRef``
    today (``{"__pirn_audit__": "pirn.security.credential_ref.CredentialRef",
    "view": "<CredentialRef:redacted>"}``), produced by ``RunRecordJson`` itself
    rather than copied here, so a scrubbed row reads back exactly like a row
    recorded after the fix. The replacement does not match the heuristic, so
    redacting twice changes nothing.
    """

    #: The one key a leaked ``CredentialRef`` was written with.
    secret_key: ClassVar[str] = "secret"
    #: A dict key written as ``.key`` in a path; anything else is ``["key"]``.
    _plain_key: ClassVar[re.Pattern[str]] = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

    @staticmethod
    def replacement() -> Any:
        """The audit view ``RunRecordJson`` writes for any ``CredentialRef``.

        Built from a placeholder credential: the audit view is a constant that
        does not depend on the secret.
        """
        return RunRecordJson.encode(CredentialRef(secret=""))

    @staticmethod
    def is_credential_shape(value: object) -> bool:
        """Whether ``value`` is a JSON object of the form ``{"secret": "<str>"}``."""
        if not ShapeGuard.is_dict(value) or len(value) != 1:
            return False
        secret = value.get(CredentialShapeRedactor.secret_key)
        return isinstance(secret, str)

    @staticmethod
    def redact(document: object) -> tuple[object, list[str]]:
        """Return ``document`` with every match replaced, and each match's path.

        Args:
            document: A value as ``json.loads`` returns it.

        Returns:
            ``(redacted, paths)``. ``redacted`` is ``document`` itself when
            nothing matched, otherwise a copy rebuilt along the changed paths;
            ``paths`` lists each match as a JSON path (``$.outputs.cred``,
            ``$.outputs.rows[2]``, ``$["odd key"]``) in document order.
        """
        paths: list[str] = []
        redacted = CredentialShapeRedactor._redact(
            document, "$", paths, CredentialShapeRedactor.replacement()
        )
        return redacted, paths

    @staticmethod
    def _redact(value: object, path: str, paths: list[str], replacement: Any) -> object:
        """Walk one value; record and replace matches below it."""
        if CredentialShapeRedactor.is_credential_shape(value):
            paths.append(path)
            return replacement
        if ShapeGuard.is_str_keyed_dict(value):
            rebuilt: dict[str, object] = {}
            changed = False
            for key, item in value.items():
                new_item = CredentialShapeRedactor._redact(
                    item, CredentialShapeRedactor._child(path, key), paths, replacement
                )
                changed = changed or new_item is not item
                rebuilt[key] = new_item
            return rebuilt if changed else value
        if ShapeGuard.is_list(value):
            items: list[object] = []
            changed = False
            for index, item in enumerate(value):
                new_item = CredentialShapeRedactor._redact(
                    item, f"{path}[{index}]", paths, replacement
                )
                changed = changed or new_item is not item
                items.append(new_item)
            return items if changed else value
        return value

    @staticmethod
    def _child(path: str, key: str) -> str:
        """The path of ``key`` under ``path``."""
        if CredentialShapeRedactor._plain_key.fullmatch(key):
            return f"{path}.{key}"
        return f"{path}[{json.dumps(key, ensure_ascii=False)}]"
