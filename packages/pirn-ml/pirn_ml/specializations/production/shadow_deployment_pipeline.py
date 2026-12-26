"""``ShadowDeploymentPipeline`` — SubTapestry harness that wraps
:class:`ShadowDeployer` for both a champion and a challenger model.

For every request the harness records a divergence event between the
two models in the configured :class:`LineageStore`. The output is a
mapping carrying the champion deployment id, the challenger deployment
id, and the recorded divergence id so downstream knots can correlate
the two registrations.

Algorithm:
    1. Receive ``champion``, ``challenger``, and ``lineage`` via process().
    2. Validate all inputs.
    3. Wire two ShadowDeployer knots in an inner Tapestry.
    4. Run via _run_inner(), record divergence event, and return ids.


References:
    N/A — pirn-native implementation.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.parameter import Parameter
from pirn.nodes.sub_tapestry import SubTapestry

from pirn_ml.deployment.shadow_deployer import ShadowDeployer
from pirn_ml.lineage_store import LineageStore
from pirn_ml.types.model_manifest import ModelManifest


@KnotFactory.knot
async def _record_divergence_and_combine(
    champion_deployment_id: str,
    challenger_deployment_id: str,
    champion: ModelManifest,
    challenger: ModelManifest,
    lineage: LineageStore,
) -> Mapping[str, Any]:
    recorded_at = datetime.now(UTC).isoformat()
    payload = json.dumps(
        {
            "champion_model_id": champion.model_id,
            "challenger_model_id": challenger.model_id,
            "recorded_at": recorded_at,
        },
        sort_keys=True,
        default=str,
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    divergence_id = f"divergence:{digest[:16]}"
    await lineage.log_event(
        "shadow_divergence",
        {
            "divergence_id": divergence_id,
            "champion_deployment_id": champion_deployment_id,
            "challenger_deployment_id": challenger_deployment_id,
            "champion_model_id": champion.model_id,
            "challenger_model_id": challenger.model_id,
            "recorded_at": recorded_at,
        },
    )
    return {
        "champion_deployment_id": champion_deployment_id,
        "challenger_deployment_id": challenger_deployment_id,
        "divergence_id": divergence_id,
    }


class ShadowDeploymentPipeline(SubTapestry):
    """Run champion and challenger through :class:`ShadowDeployer`."""

    def __init__(
        self,
        *,
        champion: Knot,
        challenger: Knot,
        lineage: Knot | LineageStore,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            champion=champion,
            challenger=challenger,
            lineage=lineage,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        champion: ModelManifest,
        challenger: ModelManifest,
        lineage: LineageStore | None = None,
        **_: Any,
    ) -> Any:
        """Shadow-deploy both the champion and challenger, record a divergence event, and return their deployment ids and the divergence id.

        Args:
            champion: Current production ModelManifest to shadow-deploy.
            challenger: Candidate ModelManifest to shadow-deploy alongside the champion.
            lineage: LineageStore for recording the divergence event.

        Returns:
            Mapping with ``champion_deployment_id``, ``challenger_deployment_id``,
            and ``divergence_id`` (an opaque digest of the two model ids and the record time).

        Raises:
            TypeError: If lineage is not a LineageStore.
        """
        if not isinstance(lineage, LineageStore):
            raise TypeError("ShadowDeploymentPipeline: lineage must be a LineageStore")
        champion_node = Parameter(
            "champion", ModelManifest, default=champion, _config=KnotConfig(id="champion")
        )
        challenger_node = Parameter(
            "challenger", ModelManifest, default=challenger, _config=KnotConfig(id="challenger")
        )
        lineage_node = Parameter(
            "lineage", LineageStore, default=lineage, _config=KnotConfig(id="lineage")
        )
        deploy_champion = ShadowDeployer(
            model=champion_node,
            registry=lineage,
            _config=KnotConfig(id="deploy-champion"),
        )
        deploy_challenger = ShadowDeployer(
            model=challenger_node,
            registry=lineage,
            _config=KnotConfig(id="deploy-challenger"),
        )
        return _record_divergence_and_combine(
            champion_deployment_id=deploy_champion,
            challenger_deployment_id=deploy_challenger,
            champion=champion_node,
            challenger=challenger_node,
            lineage=lineage_node,
            _config=KnotConfig(id="combine"),
        )
