"""``SyntheticSurveys`` — deterministic synthetic SEG-Y traces for the seismic example."""

from __future__ import annotations

import hashlib
import math
import random
import struct
from typing import ClassVar

from examples.domain_formats.seismic_survey_pipeline.trace_record import TraceRecord


class SyntheticSurveys:
    """Builds seeded trace records and names the surveys the example runs over."""

    _survey_names: ClassVar[tuple[str, ...]] = (
        "North-Sea-Block-42A",
        "Gulf-of-Mexico-GC-644",
        "Permian-Basin-3D-West",
    )

    @classmethod
    def survey_names(cls) -> tuple[str, ...]:
        """Return the survey names the example processes."""
        return cls._survey_names

    @staticmethod
    def rng(survey: str, extra: str = "") -> random.Random:
        """Return a random generator seeded from the survey name and a purpose tag."""
        key = f"{survey}|{extra}"
        seed = int(hashlib.md5(key.encode()).hexdigest(), 16) % (2**32)
        return random.Random(seed)

    @staticmethod
    def traces(survey_name: str, n_traces: int = 120, n_samples: int = 500) -> list[TraceRecord]:
        """Return synthetic trace records shaped like SegyFormat output."""
        rng = SyntheticSurveys.rng(survey_name)
        records: list[TraceRecord] = []
        for i in range(n_traces):
            # Ricker wavelet with noise
            peak_t = rng.randint(80, 200)
            amplitude = rng.uniform(0.5, 2.0)
            values: list[float] = []
            for t in range(n_samples):
                dt = t - peak_t
                ricker = (
                    amplitude
                    * (1 - 2 * (math.pi * 30 * dt * 0.002) ** 2)
                    * math.exp(-((math.pi * 30 * dt * 0.002) ** 2))
                )
                noise = rng.gauss(0, 0.05 * amplitude)
                values.append(ricker + noise)
            data = struct.pack(f">{n_samples}f", *values)
            header = {
                "CDP": i + 1,
                "OFFSET": rng.randint(100, 3000),
                "CDP_X": int(rng.uniform(400000, 400500) * 10),
                "CDP_Y": int(rng.uniform(6500000, 6500500) * 10),
                "DELRT": 0,
                "DT": 2000,
                "NS": n_samples,
            }
            records.append(TraceRecord(trace_index=i, header=header, data=data))
        return records
