"""Interface for asynchronous LLM chat backends.

Concrete providers (Anthropic, OpenAI, local engines, stub doubles)
inherit from :class:`LLMProvider` and implement :meth:`chat`,
:meth:`stream_chat`, and :meth:`close`. Pirn agent knots depend only on
this interface; the provider is constructed by the user and passed in
as a config value.

Pydantic treats providers as opaque (see
:class:`pirn.core.pirn_opaque_value.PirnOpaqueValue`), so a provider built
directly on this interface (a stub double, a local engine) is identity-keyed:
its content hash is unique to the instance, and a recorded run replayed in
another process refuses rather than substituting. HTTP providers derived from
:class:`pirn_agents.llm.base_llm_provider.BaseLLMProvider` can instead declare a
credential-free content identity (model, endpoint and request settings) so
their recorded calls replay across processes (PIR-840). Any provider can also
carry an operator-declared identity
(:meth:`~pirn.core.declarable_resource.DeclarableResource.declare_identity`,
PIR-851), which replaces both forms.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping, Sequence
from typing import Any

from pirn.core.declarable_resource import DeclarableResource

from pirn_agents.llm.stream_delta import StreamDelta


class LLMProvider(DeclarableResource):
    """Interface every async LLM provider must satisfy."""

    async def chat(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        model: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> Mapping[str, Any]:
        """Send a chat completion request and return the raw response.

        ``messages`` is a sequence of role/content mappings (the chat
        wire format used by Anthropic/OpenAI-compatible APIs).
        """
        raise NotImplementedError(f"{type(self).__name__} must implement chat()")

    def stream_chat(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        model: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> AsyncIterator[StreamDelta]:
        """Return an async iterator of :class:`StreamDelta` fragments for ``messages``.

        Two things about this declaration were wrong until PIR-833, and both
        misled callers written against the interface rather than against a
        concrete provider:

        * It was ``async def``, while every provider implements this as an async
          generator whose *call* already returns the iterator — so ``await
          provider.stream_chat(...)``, which the declaration invited, raises
          ``TypeError`` against a real provider. Call it and iterate the result.
        * It said the fragments were ``Mapping[str, Any]``; every provider
          yields the neutral :class:`StreamDelta`.

        Raises:
            NotImplementedError: Always, on the base class.
        """
        raise NotImplementedError(f"{type(self).__name__} must implement stream_chat()")

    async def close(self) -> None:
        """Release any underlying connections / resources."""
        raise NotImplementedError(f"{type(self).__name__} must implement close()")

    @property
    def prompt_cache_enabled(self) -> bool:
        """Whether this provider owns prompt caching natively.

        Defaults to ``False`` — no server-side prompt cache, so the caller
        should apply a local
        :class:`~pirn_agents.caching.result_cache.ResultCache`. Providers that
        cache stable prompt prefixes server-side override this to return
        ``True`` and must then implement :meth:`mark_prompt_cache`.
        """
        return False

    def mark_prompt_cache(
        self, messages: Sequence[Mapping[str, Any]]
    ) -> Sequence[Mapping[str, Any]]:
        """Annotate ``messages`` for the provider's native prompt cache.

        Only invoked when :attr:`prompt_cache_enabled` is ``True``. A provider
        whose native cache needs no per-message annotation may override this to
        return ``messages`` unchanged; the base raises so an enabled provider
        cannot silently skip the hook.
        """
        raise NotImplementedError(f"{type(self).__name__} must implement mark_prompt_cache()")

    def _clear_credentials(self) -> None:
        """Drop the in-memory credential reference held by the provider.

        Concrete implementations should call this from ``close()`` after
        tearing down the live SDK / client. It nulls ``self._config`` so
        the credential string (token, api key, secret) becomes garbage-
        collectable as soon as the caller drops the provider reference.
        Long-running processes that hold provider references after
        ``close()`` benefit; default deployments are unaffected.
        """
        self._config = None
