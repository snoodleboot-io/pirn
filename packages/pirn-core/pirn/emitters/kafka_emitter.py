"""Kafka emitter — publish run events to a Kafka topic."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, ClassVar

from pirn.backends.base.run_record_json import RunRecordJson
from pirn.core.optional_dependency import OptionalDependency
from pirn.emitters.emitter import Emitter

if TYPE_CHECKING:
    from pirn.core.knot_lineage import KnotLineage
    from pirn.core.run_result import RunResult
    from pirn.managers.status_event import StatusEvent


class KafkaEmitter(Emitter):
    """Publishes events as JSON messages on a Kafka topic.

    Three event types share one topic by default; use ``topic_status``,
    ``topic_lineage``, and ``topic_result`` for separate topics.

    Every message is the ``RunRecordJson`` form a history backend stores: an
    opaque value (a ``CredentialRef`` among them) is written as its audit view,
    never field by field (PIR-888).

    Construction:

    * ``KafkaEmitter(producer=<aiokafka.AIOKafkaProducer>, ...)`` —
      inject a producer (tests, advanced setups).
    * ``KafkaEmitter(topic="pirn-events", bootstrap_servers="...")``
      — build a producer lazily.
    """

    _logger: ClassVar[logging.Logger] = logging.getLogger(__name__)

    def __init__(
        self,
        *,
        producer: Any = None,
        topic: str | None = None,
        bootstrap_servers: str | None = None,
        topic_status: str | None = None,
        topic_lineage: str | None = None,
        topic_result: str | None = None,
    ) -> None:
        """Initialise the emitter.

        Either ``producer`` or ``topic`` must be supplied.

        Args:
            producer: A pre-started ``aiokafka.AIOKafkaProducer``.
                When provided, ``bootstrap_servers`` is ignored.
            topic: Default topic for all three event types.  Used as the
                fallback when per-type topics are not specified.  Also
                triggers lazy producer construction using
                ``bootstrap_servers``.
            bootstrap_servers: Kafka bootstrap server string (e.g.
                ``"localhost:9092"``).  Required when ``producer`` is
                ``None``.
            topic_status: Override topic for status events.  Falls back
                to ``topic`` when ``None``.
            topic_lineage: Override topic for lineage events.  Falls back
                to ``topic`` when ``None``.
            topic_result: Override topic for run-result events.  Falls
                back to ``topic`` when ``None``.

        Raises:
            TypeError: If neither ``producer`` nor ``topic`` is given.
        """
        if producer is None and topic is None:
            raise TypeError("provide either producer= or topic=")
        self._producer = producer
        self._topic_default = topic
        self._bootstrap = bootstrap_servers
        self._topic_status = topic_status or topic
        self._topic_lineage = topic_lineage or topic
        self._topic_result = topic_result or topic

    @staticmethod
    def _producer_class() -> Any:
        """Import ``aiokafka.AIOKafkaProducer`` lazily; the optional SDK is untyped."""
        return OptionalDependency.require("aiokafka", extra="kafka").AIOKafkaProducer

    async def _ensure_producer(self) -> Any:
        if self._producer is None:
            assert self._bootstrap is not None, "bootstrap_servers required when no producer"
            self._producer = self._producer_class()(bootstrap_servers=self._bootstrap)
            await self._producer.start()
        return self._producer

    async def _send(self, topic: str, payload: bytes, key: bytes | None) -> None:
        producer = await self._ensure_producer()
        await producer.send_and_wait(topic, payload, key=key)

    async def on_status(self, event: StatusEvent) -> None:
        """Publishes a JSON-serialised status event to the configured Kafka topic.

        Does nothing when no status topic was configured.

        Args:
            event: The status event to publish.
        """
        if self._topic_status is None:
            return
        await self._send(
            self._topic_status,
            RunRecordJson.dumps(event).encode("utf-8"),
            key=event.run_id.encode("utf-8"),
        )

    async def on_lineage(self, record: KnotLineage) -> None:
        """Publishes a JSON-serialised lineage record to the configured Kafka topic.

        The run id is used as the Kafka message key to co-locate all
        records for a given run on the same partition.  Does nothing when
        no lineage topic was configured.

        Args:
            record: The knot lineage record to publish.
        """
        if self._topic_lineage is None:
            return
        await self._send(
            self._topic_lineage,
            RunRecordJson.dumps(record).encode("utf-8"),
            key=record.run_id.encode("utf-8"),
        )

    async def on_run_result(self, result: RunResult) -> None:
        """Publishes a JSON-serialised run result to the configured Kafka topic.

        The run id is used as the Kafka message key.  Does nothing when
        no result topic was configured.

        Args:
            result: The completed run result to publish.
        """
        if self._topic_result is None:
            return
        await self._send(
            self._topic_result,
            (await RunRecordJson.dumps_off_loop([result]))[0].encode("utf-8"),
            key=result.run_id.encode("utf-8"),
        )

    async def close(self) -> None:
        if self._producer is not None:
            try:
                await self._producer.stop()
            except Exception:
                KafkaEmitter._logger.warning(
                    "KafkaEmitter: producer.stop() raised during close", exc_info=True
                )
