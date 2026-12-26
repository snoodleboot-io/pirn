"""``SyntheticStudies`` — deterministic synthetic DICOM studies for the triage example."""

from __future__ import annotations

import hashlib
import random
import struct
from typing import ClassVar

from examples.domain_formats.medical_triage_agent.dicom_record import DicomRecord
from examples.domain_formats.medical_triage_agent.study import Study


class SyntheticStudies:
    """Builds seeded studies and the fixed study manifest the example runs over."""

    _manifest: ClassVar[tuple[tuple[str, str], ...]] = (
        ("chest-ct-001", "CT"),
        ("brain-mri-002", "MRI"),
        ("chest-xr-003", "XR"),
        ("cardiac-us-004", "US"),
        ("abdomen-ct-005", "CT"),
        ("spine-mri-006", "MRI"),
    )

    @staticmethod
    def rng(study_id: str, extra: str = "") -> random.Random:
        """Return a random generator seeded from the study id and a purpose tag."""
        key = f"{study_id}|{extra}"
        seed = int(hashlib.md5(key.encode()).hexdigest(), 16) % (2**32)
        return random.Random(seed)

    @staticmethod
    def pixel_data(rows: int, cols: int, rng: random.Random) -> bytes:
        """Return ``rows * cols`` big-endian float32 gaussian samples."""
        n = rows * cols
        values = [rng.gauss(0.0, 400.0) for _ in range(n)]
        return struct.pack(f">{n}f", *values)

    @staticmethod
    def study(study_id: str, modality: str) -> Study:
        """Build one synthetic study with one to four series."""
        rng = SyntheticStudies.rng(study_id, "build")
        n_series = rng.randint(1, 4)
        records = []
        for s in range(n_series):
            rows, cols = rng.choice([(512, 512), (256, 256), (1024, 1024)])
            records.append(
                DicomRecord(
                    patient_id=hashlib.sha256(f"pt-{study_id}-{s}".encode()).hexdigest()[:16],
                    modality=modality,
                    study_date="20260502",
                    series_number=s + 1,
                    rows=rows,
                    columns=cols,
                    pixel_data=SyntheticStudies.pixel_data(rows // 8, cols // 8, rng),
                    metadata={"InstitutionName": "General Hospital", "StudyDescription": study_id},
                )
            )
        return Study(study_id=study_id, records=tuple(records))

    @classmethod
    def manifest(cls) -> tuple[tuple[str, str], ...]:
        """Return the ``(study_id, modality)`` pairs the example processes."""
        return cls._manifest
