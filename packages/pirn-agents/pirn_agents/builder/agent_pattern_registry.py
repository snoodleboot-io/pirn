"""``AgentPatternRegistry`` — the table of every shipped agentic pattern.

This registry is the single place that knows how a named pattern (``"react"``,
``"graph_rag"``, ``"debate"``) maps onto a concrete
:class:`~pirn.nodes.sub_tapestry.SubTapestry` subclass, and how the builder's
collected components and options are bound to that class's constructor.

Every pattern under ``specializations/`` is listed here (PIR-730). Before that,
three names were reachable through the facade and the rest only by importing and
hand-wiring the class — the builder advertised a breadth it did not have.
``tests/builder/test_pattern_registry_coverage.py`` now fails if a new pipeline
lands unregistered, so the table cannot silently fall behind again.

Binding is **derived, not restated**. Each row names the class and which
constructor parameter takes the runtime seed; which components are required and
which knobs are accepted come from the constructor signature itself (see
:class:`~pirn_agents.builder.pattern_descriptor.PatternDescriptor`). One binding
rule therefore serves all patterns, in place of a bespoke ``_build_x`` method per
pattern — and a pipeline that gains a required argument gains a required
component here with no edit.

The classes remain directly usable by hand; the registry adds no capability of
its own, and resolves a pattern's class only when that pattern is named.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.nodes.sub_tapestry import SubTapestry
from sweet_tea.registry import Registry

from pirn_agents._internal.json_shape import JsonShape
from pirn_agents.builder.pattern_descriptor import PatternDescriptor
from pirn_agents.builder.pattern_seed_kind import PatternSeedKind
from pirn_agents.types.messaging.agent_message import AgentMessage
from pirn_agents.types.messaging.conversation_payload import ConversationPayload


class AgentPatternRegistry:
    """Resolves pattern names to :class:`SubTapestry` subclasses and builds them."""

    _messages: ClassVar[PatternSeedKind] = PatternSeedKind.MESSAGES

    #: The pattern table: (name, class_name, seed parameter[, seed kind]).
    #: ``class_name`` is resolved through the sweet_tea ``Registry`` (PIR-870),
    #: not a hand-typed module path — see ``PatternDescriptor``'s module
    #: docstring.
    #:
    #: The seed is the constructor parameter the builder's ``.input(...)`` feeds —
    #: by convention a pipeline's first parameter, the subject it acts on. Every
    #: other required parameter is a component the caller supplies by name.
    _patterns: ClassVar[tuple[PatternDescriptor, ...]] = (
        # --- document processing
        PatternDescriptor(
            "document_ingestion",
            "DocumentIngestionPipeline",
            "source",
        ),
        # Deviates from first-parameter: for QA the *question* is what varies per
        # run, while `source` is configuration, so the question is the seed.
        PatternDescriptor(
            "document_qa",
            "DocumentQAPipeline",
            "question",
        ),
        PatternDescriptor(
            "document_summarizer",
            "DocumentSummarizerPipeline",
            "source",
        ),
        PatternDescriptor(
            "document_translation",
            "DocumentTranslationPipeline",
            "source",
        ),
        PatternDescriptor(
            "ingestion",
            "IngestionPipeline",
            "source_connector",
        ),
        # --- evaluator / optimizer
        PatternDescriptor(
            "evaluator_optimizer",
            "EvaluatorOptimizerPipeline",
            "task",
        ),
        # --- guardrails
        PatternDescriptor("fact_check", "FactCheck", "response"),
        PatternDescriptor(
            "input_guardrail",
            "InputGuardrailCheck",
            "messages",
            _messages,
        ),
        PatternDescriptor(
            "output_guardrail",
            "OutputGuardrailCheck",
            "response",
        ),
        PatternDescriptor("pii_redactor", "PiiRedactorCheck", "response"),
        # --- search
        PatternDescriptor("lats", "LatsSearch", "task"),
        # --- multi-agent
        PatternDescriptor(
            "consensus",
            "ConsensusPipeline",
            "responses",
        ),
        PatternDescriptor("debate", "DebateFramework", "topic"),
        PatternDescriptor("orchestrator", "OrchestratorAgent", "task"),
        PatternDescriptor(
            "orchestrator_workers",
            "OrchestratorWorkers",
            "tasks",
        ),
        PatternDescriptor(
            "parallel_specialists",
            "ParallelSpecialistFanOut",
            "task",
        ),
        PatternDescriptor(
            "round_robin_review",
            "RoundRobinReview",
            "response",
        ),
        # --- planning
        PatternDescriptor("plan_execute", "PlanExecutor", "plan"),
        PatternDescriptor("plan_react", "PlanReActPipeline", "task"),
        PatternDescriptor(
            "prompt_chain",
            "PromptChainPipeline",
            "task",
        ),
        # --- retrieval-augmented generation
        PatternDescriptor("adaptive_rag", "AdaptiveRAGPipeline", "query"),
        PatternDescriptor("agentic_rag", "AgenticRagPipeline", "query"),
        PatternDescriptor(
            "contextual_retrieval",
            "ContextualRetrievalPipeline",
            "query",
        ),
        PatternDescriptor("corrective_rag", "CorrectiveRAGPipeline", "query"),
        PatternDescriptor("flare_rag", "FlareActiveRagPipeline", "query"),
        PatternDescriptor("graph_rag", "GraphRAGPipeline", "query"),
        PatternDescriptor("hyde_rag", "HyDERAGPipeline", "query"),
        PatternDescriptor("multi_hop_rag", "MultiHopRAGPipeline", "query"),
        PatternDescriptor("naive_rag", "NaiveRAGPipeline", "query"),
        PatternDescriptor("rag_fusion", "RagFusionPipeline", "query"),
        PatternDescriptor("router_rag", "RouterRagPipeline", "query"),
        PatternDescriptor("self_query_rag", "SelfQueryRagPipeline", "query"),
        PatternDescriptor("self_rag", "SelfRAGPipeline", "query"),
        PatternDescriptor(
            "speculative_rag",
            "SpeculativeRagPipeline",
            "query",
        ),
        PatternDescriptor(
            "sub_question_rag",
            "SubQuestionRagPipeline",
            "query",
        ),
        # --- indexing
        PatternDescriptor(
            "auto_merging_ingestor",
            "AutoMergingIngestor",
            "text",
        ),
        PatternDescriptor(
            "parent_document_ingestor",
            "ParentDocumentIngestor",
            "text",
        ),
        PatternDescriptor(
            "raptor_tree_builder",
            "RaptorTreeBuilder",
            "text",
        ),
        # --- reasoning loops
        PatternDescriptor("react", "ReActLoop", "messages", _messages),
        PatternDescriptor("reflexion", "ReflexionPipeline", "task"),
        PatternDescriptor("rewoo", "ReWooPipeline", "goal"),
        PatternDescriptor(
            "router_fallback",
            "RouterFallbackPipeline",
            "candidates",
        ),
        PatternDescriptor("self_ask", "SelfAskPipeline", "task"),
        # --- reflection
        PatternDescriptor(
            "constitutional_filter",
            "ConstitutionalFilter",
            "response",
        ),
        # --- specialized agents
        PatternDescriptor("browser_agent", "BrowserAgent", "goal"),
        PatternDescriptor("code_agent", "CodeAgent", "task"),
        PatternDescriptor(
            "data_analyst_agent",
            "DataAnalystAgent",
            "question",
        ),
        PatternDescriptor("research_agent", "ResearchAgent", "topic"),
        PatternDescriptor("sql_agent", "SQLAgent", "question"),
        PatternDescriptor("read_write_sql_agent", "ReadWriteSQLAgent", "question"),
        # --- structured output
        PatternDescriptor(
            "enum_classifier",
            "EnumClassifierPipeline",
            "prompt",
        ),
        PatternDescriptor(
            "json_extractor",
            "JsonExtractorPipeline",
            "prompt",
        ),
        PatternDescriptor(
            "pydantic_validator",
            "PydanticValidatorPipeline",
            "prompt",
        ),
        PatternDescriptor(
            "retry_on_parse_failure",
            "RetryOnParseFailure",
            "prompt",
        ),
        PatternDescriptor(
            "yaml_extractor",
            "YamlExtractorPipeline",
            "prompt",
        ),
        # --- tool use
        PatternDescriptor(
            "parallel_tool_call",
            "ParallelToolCaller",
            "tool_calls",
        ),
        PatternDescriptor("tool_chain", "ToolChain", "initial_call"),
        # --- engine-graph conversions (PIR-856 agents-flow lane)
        PatternDescriptor("reranker", "Reranker", "query"),
        PatternDescriptor(
            "contextual_compressor",
            "ContextualCompressor",
            "query",
        ),
        PatternDescriptor(
            "contextual_chunk_enricher",
            "ContextualChunkEnricher",
            "documents",
        ),
        PatternDescriptor("fusion_retriever", "FusionRetriever", "queries"),
        PatternDescriptor(
            "sub_question_retriever",
            "SubQuestionRetriever",
            "sub_questions",
        ),
        PatternDescriptor("iterative_retriever", "IterativeRetriever", "query"),
        PatternDescriptor("corrective_router", "CorrectiveRouter", "query"),
        PatternDescriptor("tree_of_thought", "TreeOfThought", "prompt"),
        PatternDescriptor(
            "self_consistency",
            "SelfConsistencyEnsemble",
            "prompt",
        ),
        PatternDescriptor(
            "model_cascade",
            "ModelCascadeRouter",
            "request",
        ),
        PatternDescriptor("fallback_chain", "FallbackChain", "ordered"),
    )

    @classmethod
    def _descriptors(cls) -> Mapping[str, PatternDescriptor]:
        """Return the name-to-descriptor table."""
        return {descriptor.name: descriptor for descriptor in cls._patterns}

    #: sweet_tea ``Entry.label`` every pattern name is registered under, so
    #: :meth:`pattern_names` can pick its own registrations out of the shared,
    #: process-wide registry without touching anything another domain added.
    _registry_label: ClassVar[str] = "pattern"

    @classmethod
    def register_with_core_registry(cls) -> None:
        """Register every pattern name as a sweet_tea registry entry for its class.

        This is what makes a name in :meth:`pattern_names` resolvable through
        ``sweet_tea.abstract_inverter_factory.AbstractInverterFactory[Knot].create``
        — the same lookup core's YAML loader uses to resolve a ``callable:``
        reference — so a core pipeline document can name a pattern (``callable:
        react``) exactly as the builder does (``.pattern("react")``). One
        registry, not a builder-only second one.

        A handful of pattern names (e.g. ``"reranker"``) already equal the
        auto-registered, lowercased name of their own class —
        ``Registry.fill_registry()`` registers every class under
        ``class_name.lower()`` regardless of this table. Registering a second
        entry for that same key would not make it a duplicate (sweet_tea
        de-duplicates by the *whole* ``(key, class_def, library, label)``
        tuple, and the label here differs), it would make
        ``AbstractInverterFactory[Knot].create(name)`` — called with no label
        filter, exactly as core's loader calls it — raise on ambiguity. Such
        names are left alone: the class is already uniquely resolvable under
        that key, so no second entry is needed or safe to add.

        Called once, from ``pirn_agents/__init__.py``, after
        ``Registry.fill_registry()`` has already imported every pattern
        module. Safe to call again: ``Registry.register`` de-duplicates
        identical ``(key, class_def, library, label)`` tuples, and the
        already-unique-key check above is idempotent.
        """
        for name in cls._descriptors():
            target_cls = cls.descriptor(name).knot_class()
            if cls._resolves_uniquely_to(name, target_cls):
                continue
            Registry.register(name, target_cls, library="pirn", label=cls._registry_label)

    @staticmethod
    def _resolves_uniquely_to(name: str, target_cls: type[SubTapestry]) -> bool:
        """Return whether ``name`` is *already* a one-entry key for ``target_cls``."""
        matches = [
            entry
            for entry in Registry.entries()
            if entry.key == name.lower() and entry.library == "pirn"
        ]
        return len(matches) == 1 and matches[0].class_def is target_cls

    @classmethod
    def pattern_names(cls) -> tuple[str, ...]:
        """Return the sorted pattern names, confirmed against sweet_tea's Registry.

        Every name is confirmed to resolve, through the registry, to the exact
        class this table declares for it — the same check
        :meth:`register_with_core_registry` uses to decide whether a registry
        entry is needed — so this and ``AbstractInverterFactory[Knot].create(name)``
        (core's YAML loader lookup) can never disagree. A pattern has exactly one
        name: there is no second spelling for any class.

        Raises:
            LookupError: If a declared name does not resolve uniquely to its
                class through the registry (a row that core's loader could not
                build must not be advertised, and must not be dropped silently).
        """
        names = sorted(cls._descriptors())
        unresolved = [
            name
            for name in names
            if not cls._resolves_uniquely_to(name, cls.descriptor(name).knot_class())
        ]
        if unresolved:
            raise LookupError(
                "AgentPatternRegistry: pattern names not resolvable through the core "
                f"registry: {unresolved!r}"
            )
        return tuple(names)

    @classmethod
    def descriptor(cls, pattern: str) -> PatternDescriptor:
        """Return the :class:`PatternDescriptor` for ``pattern``.

        Performs no import — use :meth:`pattern_class` (or the
        descriptor's own accessors) when the class itself is needed.

        Raises:
            ValueError: If ``pattern`` is unknown.
        """
        table = cls._descriptors()
        resolved = table.get(pattern)
        if resolved is None:
            raise ValueError(
                f"AgentPatternRegistry: unknown pattern {pattern!r}; "
                f"known patterns are {sorted(table)!r}"
            )
        return resolved

    @classmethod
    def pattern_class(cls, pattern: str) -> type[SubTapestry]:
        """Return the :class:`SubTapestry` subclass a pattern name maps to.

        Raises:
            ValueError: If ``pattern`` is unknown.
        """
        return cls.descriptor(pattern).knot_class()

    @classmethod
    def required_components(cls, pattern: str) -> tuple[str, ...]:
        """Return the component names ``pattern`` cannot be built without.

        Raises:
            ValueError: If ``pattern`` is unknown.
        """
        return cls.descriptor(pattern).required_components()

    @classmethod
    def optional_parameters(cls, pattern: str) -> tuple[str, ...]:
        """Return the option names ``pattern`` accepts (all have defaults).

        Raises:
            ValueError: If ``pattern`` is unknown.
        """
        return cls.descriptor(pattern).optional_parameters()

    @classmethod
    def describe(cls, pattern: str) -> dict[str, Any]:
        """Return a printable summary of ``pattern``'s build contract.

        Raises:
            ValueError: If ``pattern`` is unknown.
        """
        return cls.descriptor(pattern).describe()

    @classmethod
    def build(
        cls,
        pattern: str,
        *,
        knot_id: str,
        input_value: Any,
        components: Mapping[str, Any] | None = None,
        options: Mapping[str, Any] | None = None,
    ) -> SubTapestry:
        """Construct the pattern's :class:`SubTapestry` from resolved parts.

        Args:
            pattern: The agentic pattern name.
            knot_id: Stable id for the generated top-level knot.
            input_value: The runtime seed, bound to the pattern's seed parameter.
            components: Live objects keyed by constructor parameter name — the
                LLM provider, memory store, embedder, tools, specialists, and
                whatever else the chosen pattern requires. See
                :meth:`required_components`.
            options: Scalar knobs keyed by constructor parameter name, each of
                which has a default. See :meth:`optional_parameters`.

        Returns:
            A constructed :class:`SubTapestry` equivalent to hand-wiring the
            corresponding pattern class.

        Raises:
            ValueError: If ``pattern`` is unknown, a required component is
                missing, or a supplied name is not a parameter of this pattern.
            TypeError: If the seed cannot be coerced to the shape the pattern
                takes.
        """
        descriptor = cls.descriptor(pattern)
        supplied_components = dict(components or {})
        supplied_options = dict(options or {})
        cls._reject_unknown(descriptor, supplied_components, supplied_options)

        bound: dict[str, Any] = {
            descriptor.seed: cls._seed_parameter(descriptor, knot_id, input_value)
        }
        missing: list[str] = []
        for name in descriptor.required_components():
            if name in supplied_components:
                bound[name] = supplied_components[name]
            elif name in supplied_options:
                bound[name] = supplied_options[name]
            else:
                missing.append(name)
        if missing:
            raise ValueError(
                f"AgentPatternRegistry: pattern {descriptor.name!r} requires "
                f"{missing!r}; supply them with .component(name, value)"
            )
        for name in descriptor.optional_parameters():
            if name in supplied_components:
                bound[name] = supplied_components[name]
            elif name in supplied_options:
                bound[name] = supplied_options[name]

        knot_class = descriptor.knot_class()
        return knot_class(_config=KnotConfig(id=knot_id), **bound)

    @classmethod
    def _reject_unknown(
        cls,
        descriptor: PatternDescriptor,
        components: Mapping[str, Any],
        options: Mapping[str, Any],
    ) -> None:
        """Fail on any supplied name the pattern's constructor does not take.

        A silently ignored ``llm=`` or a mistyped option is worse than a build
        error: the graph is wired differently from what was asked for, and
        nothing says so.

        Raises:
            ValueError: If a component or option is not a parameter of the
                pattern, or collides with the seed.
        """
        for label, supplied in (("component", components), ("option", options)):
            for name in supplied:
                if name == descriptor.seed:
                    raise ValueError(
                        f"AgentPatternRegistry: {label} {name!r} is pattern "
                        f"{descriptor.name!r}'s input seed; set it with .input(...)"
                    )
                if not descriptor.accepts(name):
                    raise ValueError(
                        f"AgentPatternRegistry: pattern {descriptor.name!r} takes no "
                        f"{label} {name!r}; it accepts components "
                        f"{list(descriptor.required_components())!r} and options "
                        f"{list(descriptor.optional_parameters())!r}"
                    )

    @classmethod
    def _seed_parameter(cls, descriptor: PatternDescriptor, knot_id: str, input_value: Any) -> Any:
        """Return the graph node ``build`` should bind to the pattern's seed input.

        A literal ``.input(...)`` value is normalised (:meth:`_coerce_seed`)
        and then wrapped in a named :class:`~pirn.core.parameter.Parameter` —
        a real graph node with lineage, bindable at run start from
        ``RunRequest.parameters[<name>]`` — rather than handed to the pattern's
        constructor as a baked config value with no lineage of its own. An
        already-built ``Knot`` (an upstream node wired in as the seed) is
        passed through unchanged: it is already a graph node.

        Args:
            descriptor: The pattern being built.
            knot_id: The stable id ``build`` derived for the generated
                top-level knot — scopes the parameter's name so two agents in
                the same tapestry never collide.
            input_value: The raw value from ``.input(...)`` (or
                :meth:`build`'s ``input_value``).

        Returns:
            The ``input_value`` unchanged if it is already a ``Knot``;
            otherwise a new ``Parameter`` defaulting to the normalised value.
        """
        if isinstance(input_value, Knot):
            return input_value
        normalised = cls._coerce_seed(descriptor, input_value)
        type_ = ConversationPayload if descriptor.seed_kind is PatternSeedKind.MESSAGES else Any
        name = f"{knot_id}:{descriptor.seed}"
        return Parameter(
            name=name,
            type_=type_,
            default=normalised,
            _config=KnotConfig(id=f"param:{name}"),
        )

    @classmethod
    def _coerce_seed(cls, descriptor: PatternDescriptor, input_value: Any) -> Any:
        """Return ``input_value`` in the shape the pattern's seed parameter takes."""
        if descriptor.seed_kind is PatternSeedKind.MESSAGES:
            return cls._normalise_messages(input_value)
        return input_value

    @classmethod
    def _normalise_messages(cls, input_value: Any) -> ConversationPayload:
        """Build the :class:`ConversationPayload` a message-seeded pattern takes.

        This is the builder's ``.input(...)`` convenience, not a knot boundary:
        the patterns themselves take only a ``ConversationPayload`` (PIR-897).
        A ``ConversationPayload`` is passed through unchanged, frame included;
        a bare string becomes a single ``user`` message; an
        :class:`AgentMessage` or a sequence of them becomes the window's
        messages under a default frame.

        Raises:
            TypeError: If ``input_value`` is none of a ``ConversationPayload``,
                a string, an :class:`AgentMessage` or a sequence of
                :class:`AgentMessage`.
        """
        if isinstance(input_value, ConversationPayload):
            return input_value
        if isinstance(input_value, str):
            return ConversationPayload((AgentMessage(role="user", content=input_value),))
        if isinstance(input_value, AgentMessage):
            return ConversationPayload((input_value,))
        if JsonShape.is_sequence(input_value):
            messages: list[AgentMessage] = []
            for index, message in enumerate(input_value):
                if not isinstance(message, AgentMessage):
                    raise TypeError(
                        f"AgentPatternRegistry: input[{index}] must be an AgentMessage, "
                        f"got {type(message).__name__}"
                    )
                messages.append(message)
            return ConversationPayload(messages)
        raise TypeError(
            "AgentPatternRegistry: this pattern's input must be a ConversationPayload, a str "
            f"or a sequence of AgentMessage, got {type(input_value).__name__}"
        )
