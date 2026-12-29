"""AgentMessage canonical form and ConversationPayload's chained digest (PIR-904)."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest import mock

from pirn.core.content_hasher import ContentHasher

from pirn_agents.types.content.text_block import TextBlock
from pirn_agents.types.messaging.agent_message import AgentMessage
from pirn_agents.types.messaging.conversation_payload import ConversationPayload

_at = datetime(2026, 1, 1, tzinfo=UTC)


def _message(i: int) -> AgentMessage:
    return AgentMessage(role="user", content=f"message {i}", created_at=_at)


def test_canonical_form_carries_every_field_and_the_blocks() -> None:
    message = AgentMessage.from_blocks(role="user", blocks=[TextBlock(text="hi")], created_at=_at)
    form = message.__pirn_canonical__()
    assert form["created_at"] == _at.isoformat()
    assert message.blocks is not None
    assert form["blocks"] == list(message.blocks)
    other = AgentMessage.from_blocks(role="user", blocks=[TextBlock(text="ho")], created_at=_at)
    plain = AgentMessage(role="user", content="hi", created_at=_at)
    digests = {ContentHasher.hash(m) for m in (message, other, plain)}
    assert len(digests) == 3
    assert len({m.content_digest for m in (message, other, plain)}) == 3


def test_a_message_digest_is_computed_once() -> None:
    message = _message(1)
    with mock.patch.object(
        ContentHasher, "content_digest", side_effect=ContentHasher.content_digest
    ) as digest:
        first = message.content_digest
        second = message.content_digest
    assert first == second
    assert digest.call_count == 1


def test_appending_k_messages_hashes_only_those_k() -> None:
    history = tuple(_message(i) for i in range(50))
    payload = ConversationPayload(history, session_id="s")
    ContentHasher.hash(payload)
    appended = (_message(100), _message(101))
    derived = payload.derive(history + appended)
    derived.reset_content_digest()  # as the engine does to an emitted payload
    with mock.patch.object(
        ContentHasher, "content_digest", side_effect=ContentHasher.content_digest
    ) as digest:
        ContentHasher.hash(derived)
        derived.reset_content_digest()
        ContentHasher.hash(derived)
    assert digest.call_count == 2  # the two new messages, and nothing else


def test_the_chain_does_not_depend_on_how_the_payload_was_built() -> None:
    messages = tuple(_message(i) for i in range(10))
    built_up = ConversationPayload((), session_id="s")
    ContentHasher.hash(built_up)
    for i in range(10):
        built_up = built_up.derive(messages[: i + 1])
        ContentHasher.hash(built_up)
    fresh = ConversationPayload(messages, session_id="s")
    assert ContentHasher.hash(built_up) == ContentHasher.hash(fresh)
    changed = ConversationPayload((*messages[:-1], _message(99)), session_id="s")
    assert ContentHasher.hash(changed) != ContentHasher.hash(fresh)
