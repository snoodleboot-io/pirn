"""``ModelSerializer`` — serialise a :class:`ModelManifest` reference to bytes.

Only the ``"json"`` format is implemented, and it serialises exactly what
the manifest holds: its metadata fields (id, algorithm, hyperparameters,
feature names, target, timestamp) as UTF-8 JSON. The manifest holds no
fitted artifact, so the artifact formats (``joblib``, ``pickle``, ``onnx``,
``xgboost-json``, ``pytorch``) raise ``NotImplementedError`` rather than
returning metadata labelled as a model file.

Algorithm:
    1. Receive ``model`` (ModelManifest) and ``format`` (str) via process().
    2. Validate format against the known set of valid formats.
    3. For ``"json"``, encode the manifest metadata to UTF-8 JSON bytes; any
       other format raises ``NotImplementedError``.

References:
    N/A — pirn-native implementation.
"""

from __future__ import annotations

import json
from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.model_manifest import ModelManifest


class ModelSerializer(Knot):
    """Serialise a :class:`ModelManifest` reference to ``bytes``."""

    valid_formats: ClassVar[frozenset[str]] = frozenset(
        {"joblib", "pickle", "onnx", "json", "xgboost-json", "pytorch"}
    )

    def __init__(
        self,
        *,
        model: Knot,
        format: Knot | str = "joblib",
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(model=model, format=format, _config=_config, **kwargs)

    async def process(self, model: ModelManifest, format: str = "joblib", **_: Any) -> bytes:
        """Serialise the ModelManifest to bytes; only the ``"json"`` metadata format is implemented.

        Args:
            model: ModelManifest reference whose metadata is serialised.
            format: Serialisation format; must be one of ``valid_formats``.

        Returns:
            UTF-8 encoded JSON bytes containing the model metadata payload.

        Raises:
            ValueError: If format is not a known serialisation format.
            NotImplementedError: For every known format except ``"json"``; those
                need a fitted artifact (joblib, onnx, torch, xgboost).
        """
        if format not in self.valid_formats:
            raise ValueError(f"ModelSerializer: format must be one of {sorted(self.valid_formats)}")
        if format != "json":
            raise NotImplementedError(
                f"ModelSerializer: format {format!r} needs a fitted model artifact "
                "(joblib / pickle / onnx / xgboost / torch), which a ModelManifest does not "
                "carry; only 'json' metadata serialisation is implemented"
            )
        payload = {
            "format": format,
            "model_id": model.model_id,
            "algorithm": model.algorithm,
            "hyperparameters": dict(model.hyperparameters),
            "feature_names": list(model.feature_names),
            "target_name": model.target_name,
            "created_at": model.created_at.isoformat(),
        }
        return json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
