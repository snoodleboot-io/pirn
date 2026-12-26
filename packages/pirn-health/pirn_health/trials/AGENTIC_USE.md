Processes clinical trial data — CDISC SDTM/ADaM dataset construction, regulatory submission artefacts, survival analysis, and real-world evidence cohort extraction — does NOT interface with EDC systems; ingest trial data via DatabaseQuerySource.

## Mental model

Trials knots map raw clinical data through the CDISC data model. The standard flow is raw EDC data → SDTM domain validation → ADaM dataset construction → statistical analysis. Regulatory artefacts (Define-XML) are generated as a final output step, not as an intermediate; wire `DefineXMLGenerator` last.

`SDTMDomainValidator` and `MedDRANormalizer` are gatekeepers. `SDTMDomainValidator` raises `ValueError` when a domain's column set or controlled-terminology values violate CDISC SDTM Implementation Guide rules. `MedDRANormalizer` requires a licensed MedDRA release loaded at init time; it will not substitute or approximate unmapped terms.

Real-world evidence (`RWECohortExtractor`) and randomised trial analysis (`RandomizedTrialAnalyzer`) are separate knots precisely because their statistical assumptions differ. Do not share a `PatientCohortBuilder` output between them without explicit covariate adjustment.

## Source map

```
pirn_health/trials/
├── adam_dataset_builder.py                   ADaMDatasetBuilder              — constructs CDISC ADaM analysis datasets (ADSL, ADAE, ADTTE, etc.)
├── clinical_event_aggregator.py              ClinicalEventAggregator         — aggregates AEs, concomitant meds, and procedures per subject
├── define_xml_generator.py                   DefineXMLGenerator              — generates CDISC Define-XML 2.0 submission metadata
├── estimand_aligned_analyzer.py              EstimandAlignedAnalyzer         — applies ICH E9(R1) estimand framework to primary endpoint analysis
├── meddra_normalizer.py                      MedDRANormalizer                — maps verbatim adverse event terms to MedDRA PT/HLT/SOC hierarchy
├── propensity_score_matcher_pipeline.py      PropensityScoreMatcherPipeline  — propensity score matching/weighting for observational studies
├── randomized_trial_analyzer.py              RandomizedTrialAnalyzer         — ITT/PP/mITT analysis with multiplicity adjustment
├── rwe_cohort_extractor.py                   RWECohortExtractor              — extracts and characterises real-world evidence cohorts
├── sdtm_domain_validator.py                  SDTMDomainValidator             — validates SDTM datasets against CDISC IG and CT
└── survival_analysis_pipeline.py             SurvivalAnalysisPipeline        — Kaplan-Meier, Cox PH, and competing-risks survival analysis
```

## Canonical pattern

Raw trial data → SDTM validate → ADaM build → survival analysis:

```python
from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn_health.trials.sdtm_domain_validator import SDTMDomainValidator
from pirn_health.trials.adam_dataset_builder import ADaMDatasetBuilder
from pirn_health.trials.meddra_normalizer import MedDRANormalizer
from pirn_health.trials.survival_analysis_pipeline import SurvivalAnalysisPipeline
from pirn.tapestry import Tapestry

with Tapestry() as t:
    sdtm_ds  = Parameter("sdtm_ds", dict)   # DS domain records (dict of domain → DataFrame)
    sdtm_ae  = Parameter("sdtm_ae", dict)   # AE domain records
    sdtm_adsl = Parameter("sdtm_adsl", dict) # ADSL source rows

    validated_ds = SDTMDomainValidator(
        domain="DS",
        records=sdtm_ds,
        _config=KnotConfig(id="validate_ds"),
    )
    normalised_ae = MedDRANormalizer(
        ae_records=sdtm_ae,
        _config=KnotConfig(id="meddra"),
    )
    adtte = ADaMDatasetBuilder(
        dataset="ADTTE",
        ds=validated_ds,
        ae=normalised_ae,
        adsl=sdtm_adsl,
        _config=KnotConfig(id="adtte"),
    )
    SurvivalAnalysisPipeline(
        adtte=adtte,
        endpoint="OS",
        _config=KnotConfig(id="km_os"),
    )

result = await t.run(RunRequest(parameters={
    "sdtm_ds": ds_domain_dict,
    "sdtm_ae": ae_domain_dict,
    "sdtm_adsl": adsl_rows_dict,
}))
km_results = result.outputs["km_os"]
```

## Anti-patterns

**Generating Define-XML before SDTM validation** — `DefineXMLGenerator` derives its ItemDef metadata from the actual column set of your SDTM datasets. Generating Define-XML from unvalidated data embeds non-compliant column names into the submission package. Always run `SDTMDomainValidator` before `DefineXMLGenerator`.

**Using `RandomizedTrialAnalyzer` on observational data** — `RandomizedTrialAnalyzer` assumes treatment assignment is random and applies ITT/PP population logic accordingly. Applying it to observational or RWE data without prior propensity score adjustment will produce biased treatment-effect estimates. Use `PropensityScoreMatcherPipeline` followed by `RWECohortExtractor` for non-randomised data.

**Loading MedDRANormalizer without a licensed release** — `MedDRANormalizer` requires a valid, locally stored MedDRA release directory provided via `KnotConfig.extra`. It does not fall back to approximate matching or public code lists. Instantiating it without a valid release path raises `RuntimeError` at the first `process()` call.

## Constraints and gotchas

- MedDRA is a licensed terminology. `MedDRANormalizer` looks verbatim terms up in a mapping you supply (`meddra_pt` is `None` for an unmapped term); pirn does not bundle or distribute MedDRA content.
- `SurvivalAnalysisPipeline` uses `lifelines` for Kaplan-Meier and Cox PH, and `pymsm` for competing risks. Both are included in `pirn[trials]`; do not pin them separately as version conflicts can occur.
- `EstimandAlignedAnalyzer` implements the `treatment-policy` and `composite-strategy` strategies (every record is kept). `hypothetical`, `while-on-treatment` and `principal-stratum` raise `NotImplementedError`: they need imputation, event-time truncation or stratum modelling.
- `ADaMDatasetBuilder` copies the source fields named in `derivations` into derived columns; it applies no CDISC derivation rules and does not check the result against the ADaM IG.
- `DefineXMLGenerator` returns a minimal XML string (one `ItemGroupDef` with an `ItemDef` per variable, attribute values escaped). It is not a complete Define-XML 2.x document and is not schema-validated.
- Install: `pip install pirn[trials]`

## Quick reference

| Task | How |
|---|---|
| Validate SDTM domain | `SDTMDomainValidator` (one knot per domain) |
| Normalise AE verbatim terms | `MedDRANormalizer` |
| Build ADaM analysis dataset | `ADaMDatasetBuilder` (specify dataset type in config) |
| Generate Define-XML | `DefineXMLGenerator` on validated SDTM datasets |
| Survival analysis | `SurvivalAnalysisPipeline` on ADTTE |
| ITT/PP efficacy analysis | `RandomizedTrialAnalyzer` |
| Estimand-aligned analysis | `EstimandAlignedAnalyzer` |
| Propensity score matching | `PropensityScoreMatcherPipeline` |
| RWE cohort | `RWECohortExtractor` → `PropensityScoreMatcherPipeline` |
| Aggregate AEs/conmeds | `ClinicalEventAggregator` |

*See also: [health AGENTIC_USE.md](../AGENTIC_USE.md)*
