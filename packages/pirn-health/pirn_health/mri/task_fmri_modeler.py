"""``TaskFMRIModeler`` — first-level GLM modeling of task-based fMRI data.

Not implemented yet. It will fit a first-level GLM (HRF model, high-pass
filter) to the BOLD data and return per-condition contrast maps.
``process()`` validates its inputs and then raises ``NotImplementedError``;
no synthetic result is produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - Friston et al. (1994) Statistical parametric maps in functional imaging.
    - nilearn GLM: https://nilearn.github.io/stable/glm/index.html
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class TaskFMRIModeler(Knot):
    """First-level GLM modeling of task-based fMRI data. Not implemented yet: raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        bold_data: Knot | dict[str, Any],
        events: Knot | list[dict[str, Any]],
        tr_sec: Knot | float,
        hrf_model: Knot | str,
        high_pass_hz: Knot | float,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            bold_data=bold_data,
            events=events,
            tr_sec=tr_sec,
            hrf_model=hrf_model,
            high_pass_hz=high_pass_hz,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        bold_data: dict[str, Any],
        events: list[dict[str, Any]],
        tr_sec: float,
        hrf_model: str,
        high_pass_hz: float,
        **_: Any,
    ) -> dict[str, Any]:
        """Fit a first-level GLM to the BOLD data using the trial events.

        Args:
            bold_data: Dict with ``n_volumes`` (int) and ``n_voxels`` (int).
            events: List of dicts each with ``onset_sec``, ``duration_sec``, and ``trial_type``.
            tr_sec: Positive repetition time in seconds.
            hrf_model: One of spm, glover, fir.
            high_pass_hz: Positive high-pass filter cutoff in Hz.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If bold_data is not a dict or events is not a list.
            ValueError: If hrf_model is invalid or tr_sec/high_pass_hz are not positive.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        if not isinstance(bold_data, dict):
            raise TypeError("TaskFMRIModeler: bold_data must be a dict")
        if not isinstance(events, list):
            raise TypeError("TaskFMRIModeler: events must be a list")
        valid_hrf_models = frozenset({"spm", "glover", "fir"})
        if not isinstance(hrf_model, str) or hrf_model not in valid_hrf_models:
            raise ValueError(
                f"TaskFMRIModeler: hrf_model must be one of {sorted(valid_hrf_models)}"
            )
        if not isinstance(tr_sec, (int, float)) or float(tr_sec) <= 0:
            raise ValueError("TaskFMRIModeler: tr_sec must be > 0")
        if not isinstance(high_pass_hz, (int, float)) or float(high_pass_hz) <= 0:
            raise ValueError("TaskFMRIModeler: high_pass_hz must be > 0")
        for event_index, event in enumerate(events):
            if "trial_type" not in event:
                raise ValueError(
                    f"TaskFMRIModeler: events[{event_index}] missing required field 'trial_type'; "
                    f"got: {list(event)}"
                )
        raise NotImplementedError(
            "TaskFMRIModeler: real implementation needs a first-level GLM on the BOLD data (for "
            "example nilearn FirstLevelModel); no synthetic result is produced"
        )
