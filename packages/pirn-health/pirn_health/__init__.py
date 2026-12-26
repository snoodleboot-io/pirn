"""Healthcare / Genomics / Imaging / EEG-MEG / Wearables / Pathology / Trials.

The health domain provides an orchestration surface for clinical and
biomedical pipelines built from pirn ``Knot`` units of work. Sub-areas:

* :mod:`pirn_health.clinical` — FHIR / OMOP / clinical NLP knots
* :mod:`pirn_health.genomics` — sequencing / variants / expression
* :mod:`pirn_health.mri` — DICOM / NIfTI / volumetrics
* :mod:`pirn_health.eeg_meg` — EEG / MEG signal pipelines
* :mod:`pirn_health.wearables` — ECG / HRV / sleep / glucose
* :mod:`pirn_health.pathology` — WSI tile / cell / mitosis
* :mod:`pirn_health.trials` — SDTM / ADaM / define-XML / MedDRA

Heavy SDKs (``pydicom``, ``mne``, ``nibabel``, ``pyfaidx``, ``pysam``,
``fhir.resources``) are **not** imported at package load time. The
knot classes import without the optional extra, so the surface can be wired
without it. To run the knots that wrap those SDKs, install with::

    pip install 'pirn-health[health]'

A knot whose algorithm is not implemented yet validates its inputs and then
raises ``NotImplementedError``; it never returns a made-up result.
"""

import warnings

from pirn.core.registry_visibility import RegistryVisibility
from sweet_tea.registry import Registry
from sweet_tea.sweet_tea_warning import SweetTeaWarning

with warnings.catch_warnings(record=True) as _skip_warnings:
    warnings.simplefilter("always", SweetTeaWarning)
    Registry.fill_registry(module=__name__, library="pirn")
RegistryVisibility.log_skips(
    _skip_warnings,
    package=__name__,
    extra_hint=(
        "install the matching optional extra — see pyproject.toml "
        "[project.optional-dependencies], e.g. pirn-health[health]"
    ),
)

__all__: list[str] = []
