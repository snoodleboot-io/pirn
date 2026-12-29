"""The full conversational state passed between agent knots."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pirn.core.content_hasher import ContentHasher
from pirn.core.payload import Payload
from pirn.core.pirn_opaque_value import PirnOpaqueValue
from pirn.exceptions.unhashable_value_error import UnhashableValueError

from pirn_agents.types.messaging.agent_message import AgentMessage
from pirn_agents.types.messaging.conversation_frame import ConversationFrame


class ConversationPayload(Payload[ConversationFrame, tuple[AgentMessage, ...]]):
    """Conversation history plus its :class:`ConversationFrame` lineage.

    ``ConversationPayload`` is
    ``Payload[ConversationFrame, tuple[AgentMessage, ...]]`` (ADR
    agents-speaks-core WS6b) — ``data`` is the ordered tuple of
    :class:`AgentMessage`, ``metadata`` is the
    :class:`~pirn_agents.types.messaging.conversation_frame.ConversationFrame`
    describing the window (session/turn ids, token count, truncation state,
    and the free-form ``extra`` bag). It replaces ``AgentContext`` (deleted,
    PIR-864).

    Attributes
    ----------
    messages:
        Ordered tuple of :class:`AgentMessage` covering the conversation so
        far (the payload's ``data``).
    extra:
        Mapping for intermediate state shared between knots (parsed
        intents, retrieved memories, partial plans). Defaults to an empty
        dict. Named ``extra`` because :attr:`Payload.metadata` names the frame.

    Data digest (PIR-904)
    ---------------------
    The ``data`` digest is a hash chain over the messages' own cached digests
    (:attr:`AgentMessage.content_digest`), built with
    :meth:`ContentHasher.chain_digest <pirn.core.content_hasher.ContentHasher.chain_digest>`.  A payload derived from this one whose messages begin with this
    payload's messages resumes the chain where this one ended, so a
    conversation that appends ``k`` messages per turn hashes ``k`` messages a
    turn instead of all of them: the per-turn cost no longer grows with the
    conversation.  The chain survives
    :meth:`~pirn.core.payload.Payload.reset_content_digest`: the messages are a
    tuple of frozen values and cannot have changed.
    """

    #: The (messages, chain value) this payload's digest was built from, and
    #: the prefix a derived payload may resume from.  Class defaults so a
    #: payload unpickled from before these existed still has them.
    _chain: tuple[tuple[AgentMessage, ...], str] | None = None
    _chain_hint: tuple[tuple[AgentMessage, ...], str] | None = None

    def __init__(
        self,
        messages: Sequence[AgentMessage] = (),
        *,
        extra: Mapping[str, Any] | None = None,
        session_id: str | None = None,
        turn_id: str | None = None,
        token_count: int = 0,
        truncated: bool = False,
    ) -> None:
        frame = ConversationFrame(
            session_id=session_id,
            turn_id=turn_id,
            token_count=token_count,
            truncated=truncated,
            extra=dict(extra or {}),
        )
        super().__init__(metadata=frame, data=tuple(messages))

    def derive(
        self, messages: Sequence[AgentMessage], **frame_overrides: Any
    ) -> ConversationPayload:
        """Build a new :class:`ConversationPayload` derived from this one.

        Inherits every :class:`ConversationFrame` field from this payload
        (``session_id``, ``turn_id``, ``token_count``, ``truncated``,
        ``extra``) and pairs them with the new ``messages``. Any frame
        field may be overridden via ``frame_overrides``.

        Args:
            messages: The new message tuple to carry in the derived payload.
            **frame_overrides: Overrides for any :class:`ConversationFrame`
                field.

        Returns:
            A new ``ConversationPayload`` with the derived frame and
            ``messages``.
        """
        fields: dict[str, Any] = {
            "session_id": self.metadata.session_id,
            "turn_id": self.metadata.turn_id,
            "token_count": self.metadata.token_count,
            "truncated": self.metadata.truncated,
            "extra": dict(self.metadata.extra),
        }
        fields.update(frame_overrides)
        derived = ConversationPayload(messages, **fields)
        # Offer this payload's finished chain to the derived one, which resumes
        # from it if its messages extend these.
        derived._resume_chain_from(self._chain)
        return derived

    def _resume_chain_from(self, chain: tuple[tuple[AgentMessage, ...], str] | None) -> None:
        """Remember a finished chain this payload's digest may continue."""
        self._chain_hint = chain

    def _content_digest(self) -> str:
        """The chained digest of the messages (see the class docstring)."""
        digest = self._data_digest
        if digest is None:
            try:
                digest = f"sha256-chain:{self._chain_value()}"
            except UnhashableValueError:
                # A message holding a block with no content form: as the base
                # class does, fall back to this instance's own identity token.
                return f"identity:{self._pirn_identity_token()}"
            self._data_digest = digest
        return digest

    def _chain_value(self) -> str:
        messages = self._data
        if not messages:
            # The empty conversation: a fixed value, never a resumable prefix.
            return ContentHasher.chain_digest(None, "")
        start = 0
        value: str | None = None
        for known in (self._chain, self._chain_hint):
            if known is None:
                continue
            prefix, prefix_value = known
            if len(prefix) <= len(messages) and messages[: len(prefix)] == prefix:
                start, value = len(prefix), prefix_value
                break
        for message in messages[start:]:
            value = ContentHasher.chain_digest(value, message.content_digest)
        if value is None:  # unreachable: messages is not empty
            raise AssertionError("a non-empty conversation produced no chain")
        self._chain = (messages, value)
        return value

    def __getstate__(self) -> dict[str, Any]:
        """Drop the chain caches from copies and pickles, as the data digest is."""
        state = super().__getstate__()
        state.pop("_chain", None)
        state.pop("_chain_hint", None)
        return state

    @staticmethod
    def _audit_all(values: tuple[PirnOpaqueValue, ...]) -> list[Any]:
        """Audit each child through the ``PirnOpaqueValue`` contract it shares with this value."""
        return [value._pirn_audit_dict() for value in values]

    def _pirn_audit_dict(self) -> dict[str, Any]:
        audit = dict(super()._pirn_audit_dict())
        audit["messages"] = self._audit_all(self.data)
        return audit

    def __repr__(self) -> str:
        return f"{type(self).__name__}(messages={self.data!r}, frame={self._metadata!r})"
