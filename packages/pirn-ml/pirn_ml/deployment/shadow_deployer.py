"""``ShadowDeployer`` — record a shadow deployment of a new model alongside
an existing one.

This knot is a record keeper, not a serving layer: it does not route
traffic. It writes a ``shadow_deployment`` event to the configured
:class:`LineageStore` and returns the generated deployment id so downstream
knots can reference the record. The id is an opaque identifier (a digest of
the model id and the UTC timestamp), not a computed result.

Algorithm:
    1. Receive ``model`` (ModelManifest) and ``registry`` (LineageStore) via process().
    2. Validate that model is a ModelManifest.
    3. Record the current UTC timestamp as deployed_at.
    4. Derive an opaque deployment_id from SHA-256(model_id + deployed_at).
    5. Log a ``shadow_deployment`` lineage event.
    6. Return the deployment_id string.

Identifier:
    deployment_id = "shadow:" + sha256(model_id || deployed_at_iso)[:16]

References:
    N/A — pirn-native implementation.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.lineage_store import LineageStore
from pirn_ml.types.model_manifest import ModelManifest


class ShadowDeployer(Knot):
    """Register a shadow deployment for a :class:`ModelManifest`."""

    def __init__(
        self,
        *,
        model: Knot,
        registry: Knot | LineageStore,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(model=model, registry=registry, _config=_config, **kwargs)

    async def process(self, model: ModelManifest, registry: LineageStore, **_: Any) -> str:
        """Log a shadow deployment event to the lineage store and return the generated deployment_id.

        Args:
            model: ModelManifest reference to register as a shadow deployment.
            registry: LineageStore used to log the shadow deployment event.

        Returns:
            Opaque deployment_id string prefixed with ``"shadow:"``.

        Raises:
            TypeError: If model does not resolve to a ModelManifest.
        """
        if not isinstance(model, ModelManifest):
            raise TypeError("ShadowDeployer: model must resolve to a ModelManifest")
        deployed_at = datetime.now(UTC)
        deployment_id = self._derive_deployment_id(model, deployed_at)
        await registry.log_event(
            "shadow_deployment",
            {
                "deployment_id": deployment_id,
                "model_id": model.model_id,
                "algorithm": model.algorithm,
                "deployed_at": deployed_at.isoformat(),
            },
        )
        return deployment_id

    def _derive_deployment_id(self, model: ModelManifest, deployed_at: datetime) -> str:
        payload = json.dumps(
            {
                "model_id": model.model_id,
                "deployed_at": deployed_at.isoformat(),
            },
            sort_keys=True,
            default=str,
        )
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        return f"shadow:{digest[:16]}"
