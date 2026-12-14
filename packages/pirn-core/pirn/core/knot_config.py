from __future__ import annotations

import re
from typing import TYPE_CHECKING, Annotated, Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

from pirn.core.concurrency.concurrency_limits import ConcurrencyLimits
from pirn.core.error_policy import ErrorPolicy
from pirn.core.knot_retry_policy import KnotRetryPolicy
from pirn.core.value_retention_mode import ValueRetentionMode

if TYPE_CHECKING:
    pass


class KnotConfig(BaseModel):
    """Framework configuration attached to a single knot instance.

    Users supply this via the reserved ``_config=`` keyword argument when
    constructing a knot.  All fields except ``id`` have sensible defaults so
    callers only set what they need to override.

    Knot ids are required and must be supplied explicitly.  Auto-generated ids
    produce lineage records that are hard to read and impossible to query
    reliably across runs; explicit ids keep lineage human-readable and stable.

    Attributes:
        id: Stable, unique identifier for the knot.  Allowed characters:
            alphanumeric, underscore, hyphen, dot, colon.  Max 256 characters.
            Required; no default is generated.
        validate_io: When ``True`` (default), inputs and outputs are validated
            against the ``process()`` signature using Pydantic
            ``TypeAdapter``\\s at each invocation.  Set ``False`` only in
            performance-critical hot paths where types are already guaranteed.
        error_policy: Controls how the scheduler reacts when this knot's
            upstream parents fail or are skipped.  Defaults to
            ``ErrorPolicy.SKIP_IF_PARENT_FAILED``.
        description: Optional human-readable description surfaced in
            visualisations and generated documentation.
        tags: Free-form string tags used for grouping and filtering in
            visualisations.
        transport: Per-knot ``DataTransport`` override.  When set, the engine
            uses this transport for writing this knot's output instead of the
            tapestry-level default.  ``None`` means "inherit from the
            tapestry".  Excluded from ``model_dump`` so it does not appear in
            lineage hashes.
        concurrency_group: The concurrency group the knot is admitted under,
            or ``None``.  Excluded from ``model_dump`` so it does not appear
            in lineage hashes.
        timeout: Seconds one dispatch of the knot may take before the engine
            cancels it and records ``Err(KnotTimeoutError)``; ``None`` (the
            default) for no limit.  Bounds each attempt, not the retry
            budget.  Excluded from ``model_dump``.
        retry: A ``KnotRetryPolicy`` the engine applies when a dispatch ends
            in ``Err``, or ``None`` (the default) for a single attempt.  The
            attempt count lands in ``KnotLineage.extra["attempts"]``.
            Excluded from ``model_dump``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    _knot_id_re: ClassVar[re.Pattern[str]] = re.compile(r"^[a-zA-Z0-9_\-\.:]{1,256}$")

    id: str = Field(
        ...,
        description="Stable identifier for this knot.  Required.",
        min_length=1,
    )

    @field_validator("id")
    @classmethod
    def validate_id_characters(cls, id_value: str) -> str:
        if not cls._knot_id_re.match(id_value):
            raise ValueError(
                f"knot id {id_value!r} contains invalid characters. "
                "Allowed: alphanumeric, underscore, hyphen, dot, colon. Max length: 256. "
                "Null bytes, path separators, whitespace, and control characters are not permitted."
            )
        return id_value

    validate_io: bool = Field(
        default=True,
        description="If True, inputs and outputs are validated against "
        "the process() signature using Pydantic TypeAdapters.",
    )
    error_policy: ErrorPolicy = Field(
        default=ErrorPolicy.SKIP_IF_PARENT_FAILED,
        description="How this knot reacts to upstream failures or skips.",
    )
    description: str | None = Field(
        default=None,
        description="Human-readable description for visualisation and docs.",
    )
    tags: tuple[str, ...] = Field(
        default=(),
        description="Free-form tags for grouping in visualisations.",
    )
    transport: Annotated[Any, Field(default=None, exclude=True)] = None
    """Per-knot transport override (Pass 2).

    When set, the engine uses this transport for writing this knot's output
    instead of the tapestry-level default.  The field is excluded from
    ``model_dump`` so it never appears in lineage hashes (which must remain
    stable regardless of which transport is in use).

    Pass an :class:`~pirn.core.transport.data_transport.DataTransport`
    instance; ``None`` means "inherit from the tapestry".
    """
    concurrency_group: str | None = Field(default=None, exclude=True)
    """The concurrency group this knot is admitted under (PIR-841).

    When the run's ``ConcurrencyLimits.groups`` caps this group, at most that
    many knots of the group are in flight at once; the knot still counts
    against ``max_in_flight`` too.  A group the limits do not list bounds
    nothing.  ``None`` (the default) puts the knot in no group.

    A knot belongs to at most one group.  Names follow the knot id charset.

    Excluded from ``model_dump``, like ``transport``: which budget a knot
    waits in says nothing about what it computes, so it must not reach
    ``knot_config_hash``.  Including it would change the hash of every knot
    and stop every existing recording from replaying.
    """

    @field_validator("concurrency_group")
    @classmethod
    def validate_concurrency_group(cls, group: str | None) -> str | None:
        if group is None:
            return None
        return ConcurrencyLimits.validate_group_name(group)

    timeout: Annotated[float, Field(gt=0)] | None = Field(default=None, exclude=True)
    """Seconds one attempt of this knot may run (ADR agents-speaks-core, WS0).

    The engine runs each dispatch under ``asyncio.wait_for``; on expiry the
    attempt is cancelled and the knot's result is ``Err(KnotTimeoutError)``.
    A knot executing on a worker thread or a remote worker is not stopped —
    the engine records the timeout and moves on, as on run cancellation.

    Excluded from ``model_dump`` for the same reason as ``concurrency_group``:
    how long a knot may take says nothing about what it computes, so it must
    not reach ``knot_config_hash`` or invalidate existing recordings.
    """
    retry: Annotated[KnotRetryPolicy | None, Field(default=None, exclude=True)] = None
    """How the engine re-dispatches this knot after an ``Err`` (WS0).

    ``None`` means one attempt.  With a policy, an attempt that ends in
    ``Err`` — a raised exception, a failed output validation, a timeout — is
    re-dispatched with the same inputs after the policy's backoff, until an
    attempt succeeds, the policy's ``is_retryable`` rejects the failure, or
    ``max_attempts`` is spent.  The loop lives in the engine's dispatch path
    (``GovernedDispatch``), never inside ``Knot.__call__``.

    Excluded from ``model_dump``: a retry policy carries callables and, like
    ``timeout``, describes resilience rather than computation.
    """
    value_retention: ValueRetentionMode = Field(default=ValueRetentionMode.STORE, exclude=True)
    """Whether the engine keeps this knot's output in the ``DataStore`` (PIR-885).

    ``STORE`` (the default) puts every successful output into the store, as
    pirn always has.  ``RECOMPUTE`` skips the write; lineage still records the
    output hash and marks the value as not stored, and a replay re-executes the
    knot on its replayed inputs and verifies the new output against that hash.
    See :class:`~pirn.core.value_retention_mode.ValueRetentionMode`.

    Excluded from ``model_dump``, so it never reaches ``knot_config_hash``.
    Where a value is kept says nothing about what the knot computes: the same
    knot on the same inputs yields the same output under either mode.  Hashing
    it would also make the setting impossible to change on a recorded
    pipeline — flipping a knot to ``RECOMPUTE`` to save space would stop every
    earlier recording of it from replaying, and adding the field at all would
    have changed the hash of every knot and invalidated every recording.
    """
