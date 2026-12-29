# Changelog

All notable changes to pirn are documented here.

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

### Changed

#### Five file-format readers raise instead of dropping data (PIR-872)
- **New `pirn.exceptions.data_loss_error.DataLossError`** (a `PirnError` and a `ValueError`) is raised for content a record cannot represent.
- Objects outside a reader's record shape are not data loss, so instead of raising, they are named in `skipped_*` fields. Examples: histograms, chromatograms, DLIS static metadata, and the GTS bulletin headers and BUFR messages wrapped around GRIB.
- **Breaking:** files that used to load partially now raise. Each record gains new fields.
  - **GRIB:** truncated, corrupt or stepped-over messages raise, and so does a payload containing no GRIB message.
    - Wrapper bytes (GTS bulletins, BUFR) are listed in `skipped_bytes`.
    - Every field of a multi-field message is read (only the first was).
    - Missing points are NaN instead of 9999.
    - A `header` field carries the grid, time and MARS keys.
  - **ROOT:** jagged and string branches raise instead of emitting raw object pointers as data, and so does a file with no tree. Directories no longer appear as trees. Records carry `dtypes`, `shapes` and `skipped_objects`.
  - **NIfTI:**
    - `data` keeps the stored dtype instead of always `float64` (int64 values above 2^53 were rounded); read it using `dtype`.
    - Header extensions are kept in `extensions` and written back on encode.
    - Encoding more than one record raises.
    - Files with extensions need `nibabel>=5.3`, which is now pirn-health's floor. Older nibabel raises `BackendCapabilityError` naming the version.
  - **mzML:**
    - `retention_time` is really in seconds; minutes were returned as seconds.
    - Records carry `id`, `extra_arrays`, `precursors`, `scans`, `params` and `skipped_chromatograms`.
    - Chromatogram-only files raise.
    - A record with precursors or params can no longer be re-encoded, because those cannot be written.
  - **DLIS:** encrypted segments, major or critical parse problems, object arrays and files with no frames raise. Records carry `logical_file`, `dtype`, `shape`, `units` and `skipped_objects`.
#### Runs release values their consumers no longer need; history keeps hashes, lineage stays complete (PIR-904)
Every knot's lineage row still records its input hashes, output hash and config and source identity. What changes is where values live. They live in the run's content-addressed `DataStore`, which is configurable: in memory, local disk, Valkey, S3, GCS or Azure. They are not held in the run or copied into history.

- **Breaking: `RunResult.outputs` is a read-through `RunOutputs` mapping** with the same mapping API.
  - Requested terminals, and values the `DataStore` does not hold (`RECOMPUTE`, or over `max_value_bytes`), are kept in memory.
  - Every other output is dropped from the run's memory once all its children have received it, and is read back from the store by hash when you look it up.
  - If the store no longer holds a value, the lookup raises `OutputNotRetainedError` naming the knot and hash. It is not a `KeyError`, so `.get()` cannot quietly return a default.
  - A chain of 32 MiB outputs on a local-disk store now peaks at 96 MiB however long it is. Before, memory grew by 32 MiB per knot.
- **Breaking: history stores output hashes, not values.**
  - This applies to SQLite, DuckDB, Postgres and `InMemoryHistory`. They also no longer keep a second copy of the lineage in the run record.
  - Read values with `run.reading_values_from(data_store)` or `DataStore.get(lineage.output_hash)`.
  - SQLite and Postgres move to history schema 6, which adds a lineage `seq` column. Older runs read back unchanged.
  - A 20,000-row payload through 8 knots now writes a 4.4 KB run record instead of 6.8 MB, and `record_run` takes about 1 ms instead of 268 ms.
  - Status emitters send output hashes, not values.
- **Breaking: in-memory retention is bounded by size.**
  - `InMemoryDataStore` evicts least-recently-used values once an estimated 256 MiB budget (`max_total_bytes`, also on `ValueRetention`) is exceeded, in addition to the 10,000-value cap.
  - `ValueEvictedError` takes `ceiling=` instead of `max_values=`.
  - `InMemoryHistory` evicts in constant time, and its latest-row lookup no longer scans: `record_run` at the bound takes 0.06 ms instead of 11 ms.
- **Breaking: canonical form 2.** `ContentHasher.canonical_version` is recorded on every run in `runtime_info["pirn_canonical_version"]`. Three forms hash differently, so recordings and cache entries keyed by them miss once:
  - `bytes` longer than 64 KiB, which now hash by length and SHA-256 instead of hex;
  - `AgentMessage`, which has a canonical form and a cached digest;
  - `ConversationPayload`, whose digest chains per-message digests, so appending k messages hashes only those k.

  All other hashes are unchanged, including the row hashes `RowHasher` stores.
- **Transports share one copy of a parent's value among its children,** as `InlineTransport` already did. A child that mutates its input in place now affects its siblings.
  - `FilesystemTransport` serialises, hashes and does its IO off the event loop.
  - `SmartTransport` and `max_value_bytes` size values without serialising them.
  - One parent read by 8 children used to cost 9 deserialisations and 320 MiB; now it is 2 deserialisations and 96 MiB.

#### The upserter writes concurrently within the run's limits, and the knot checker resolves classes instead of matching names (PIR-872)
- **`IncrementalUpserter.upsert` runs a document's delta writes and deletes concurrently.** Each write beyond the first holds a slot of the run's admission gate under the calling knot's identity, so writes count against that knot's `ConcurrencyLimits` group (`ingest_docs` and `max_concurrency` in `IngestionPipeline`) and against `max_in_flight`. Writes take free slots without waiting, so they cannot deadlock.
  - Without a run or a group limit, at most 8 writes run at once.
  - New keyword `upsert(..., knot=)`, which `DocumentIngest` passes.
  - Re-indexing 200 changed chunks against a store with 5 ms writes takes 0.15 s instead of 1.06 s.
  - With several failures, the one raised is the earliest in operation order among those that have failed.
- **Convention gate: knot constructors are judged by what the callee resolves to,** not by its name.
  - Only these count as wiring: pirn's fan-in node classes (`Map`, `ZipMap`, `DictMap`, `Aggregator`, `Reduce`, `Parameter`) and their subclasses, `KnotConfig` and its subclasses, and pure builtins that are not shadowed.
  - A user class named `Map` or `FooConfig`, or a callee the checker cannot resolve, is not wiring.
  - The `_bootstrap` seam exemption is removed, so the five framework roots are the only exemption.
  - Test code is no longer exempt from `reexport_module`.

#### pirn-agents memory, retrieval and conversation knots scale with their inputs (PIR-904)
- **Near-duplicate grouping** scores only candidate pairs, using an inverted index and a size bound, instead of every pair. `MemoryConsolidator` runs it off the event loop. With 3,200 records it is 7–75x faster depending on vocabulary, and the groups are unchanged.
- **Breaking: `KeyedLineageStore.put` writes its lineage row directly** instead of running a one-knot `Tapestry`. A put takes 0.09 ms instead of 3.5 ms. The run record keeps `run_path` and `actor` as before, and a write made inside a run now records that run as `parent_run_id`, so `RunHistory.children_of` returns it. The record has `dispatcher="KeyedLineageStore"` and no source snapshot, status events, environment or runtime info.
- **Breaking: `InMemoryVectorStore`** keeps vectors in one numpy matrix with cached norms and selects the top k with `argpartition`.
  - A top-10 query over 16,000 384-dimension vectors takes 2.4 ms instead of 196 ms.
  - Retained memory is 53 MB instead of 201 MB.
  - Mixed vector dimensions now raise at upsert instead of at query.
  - Equal scores come back in insertion order.
- **`Bm25Index`** keeps postings, so a query visits only documents containing its terms. A rare-term search over 16,000 documents takes 0.01 ms instead of 8.5 ms.
- **`ConversationMemoryPruner`** prunes in a single pass. 8,000 messages behind 8,000 system messages took 3.6 s and now take 3.1 ms.
- **`InputMessageScrubber`** makes one thread hop per window instead of two per message, and returns unchanged messages as-is.
- **`InMemoryGraphStore`** deletes a hub's edges in time linear in its degree. A 16,000-edge hub took 3.1 s and now takes 9.7 ms.
- **`TokenCounter` caches** at most `max_cache_entries` texts (default 4,096), evicting the least recently used.

#### pirn-data writes in batches, reads only the batch's keys and dedups in near-linear time (PIR-904)
- **Breaking: batched loaders write inside one transaction.** `DimTableLoad`, `FactTableLoad`, the Data Vault hub, link and bridge loaders, `BridgeTableBuilder`, `PartitionedOverwrite`, `ScdType5MiniDimWithCurrent`, `ScdType6Hybrid`, the analytics model knots (staging, intermediate, mart) and `GeoEnricher` now:
  - fetch the existing keys once and classify rows in memory;
  - write each statement kind with one `execute_many`, inside one transaction, like `ScdType1` and `ScdType2` already did. They used to make two or three round trips per row.
  - With 2,000 rows on in-memory SQLite, each is 20–40x faster (for example `DimTableLoad` 0.63 s → 0.016 s). On a networked database the old cost was rows × round-trip latency.
  - They now require a pool that supports `transaction()`.
- **Breaking: a batch that would duplicate a natural key raises.** `DimTableLoad`, the Data Vault hub and link loaders, `ScdType5MiniDimWithCurrent` and `ScdType6Hybrid` check the keys they inserted, inside the transaction. If one natural key would end up on two rows, they raise `ValueError` and nothing is written. This happens, for example, with 'abc' and 'ABC' under a case-insensitive collation.
- **SCD reads.** `ScdType1`, `ScdType2` and `ScdType7` read only the batch's keys instead of the whole current target table. A 100-row batch against a 16,000-row target is now 15x faster, and the time no longer grows with the target. Index the key column.
- **`FuzzyDeduplicator`** clusters with union-find and skips pairs whose lengths cannot reach the threshold. 400 rows in one block now take 0.03 s instead of 7.5 s. Output is unchanged.
- **`DaskCompute` and `IbisToTable`** count rows in the engine instead of materialising the result. Dask peak memory is flat (32M rows: 1.7 GB → 268 MB), and `IbisToTable` at 8M rows takes 1.8 s instead of 69 s.
- **`RowHasher`** skips a strict hash attempt that was bound to fail for rows holding datetimes or decimals. It is about 25% faster, and hashes are unchanged.
#### The engine's per-run and per-knot costs no longer grow with graph or module size (PIR-904)
- **Lineage identity is computed once.** A knot's source record, config hash and literal-values hash are cached per class and per config instead of recomputed on every run. On Python 3.11 and 3.12, class-based knots re-read and re-parsed their whole module on every run: a warm run of 100 class knots from a 2,000-line module took 32 ms per knot, now 0.13 ms. Hashes are byte-identical.
- **Status emitters no longer make wide graphs quadratic.** Pending `on_status` deliveries leave the run's set as they finish instead of being re-scanned on every event. An 8,000-knot flat graph with one emitter went from 16 s to 2.1 s. Drain order and first-failure surfacing are unchanged.
- **Knots added mid-run cost the batch, not the graph.** Absorbing newcomers (extensible runs, `LoopSubTapestry`) checks cycles and binds parameters for the newcomers only, and inserts them into the existing topological order instead of re-sorting. `LoopSubTapestry` iterations went from 7–9 ms to 1.8 ms each, flat in loop length. Reported order is unchanged.
- **A capped `Map` fan-out creates work only when it can run.** With `max_in_flight`, each element's inputs and task are created when a slot frees: 100,000 elements under a cap of 4 peak at 9.6 MiB instead of 184 MiB. Retry, timeout, ordering and first-failure-cancels-the-rest are unchanged.
- **Knot construction reuses its class's pydantic adapters and `process()` signature,** 6–13x faster.
- **The YAML pipeline loader orders nodes with a heap** instead of re-sorting each step. A 16,000-node wide pipeline loads in 49 ms instead of 2.9 s.
- Hashing a mapping of hooked values sorts entries by key label first. Hashes are byte-identical.

#### Signal estimators and propensity matching no longer loop in Python (PIR-904)
- **pirn-signal:** `SampleEntropy`, approximate entropy (`EntropyEstimator`) and `CorrelationDimensionEstimator` count template matches with blocked numpy broadcasting instead of a Python loop over every pair: about 30–90x faster at 800 samples, with peak memory bounded by a block size. They are still O(N²); only the constant dropped. `RecurrenceAnalyzer` extracts diagonal and vertical lines by run-length encoding (8x on an 800×800 matrix), `SSADecomposer` averages anti-diagonals by convolution, `ARModelEstimator` (`yule_walker`) computes residuals by convolution, `PitchEstimator` autocorrelates by FFT in batches (7x), and `VADDetector` computes frame energy in one pass (38x). Results match the previous implementations; `ARModelEstimator` residuals are now computed in floating point for integer-typed signals, which the old copy truncated.
- **pirn-health:** `PropensityScoreMatcherPipeline` sorts controls by propensity once and searches only the caliper window around each treated record, instead of scanning and sorting every control per treated record: about 270x faster at 8,000 records. Greedy order, tie-breaking and matches are unchanged.

#### Placeholder knots raise instead of returning made-up results (PIR-872)
Knots that returned fabricated output (hash-derived scores, constants, renamed inputs, a different algorithm than the one asked for) now validate their inputs and raise `NotImplementedError` naming what the real implementation needs. There is no switch that brings the old output back. Knots whose output was real keep it; several partial knots are now implemented.

- **Breaking: these knots now raise `NotImplementedError` when run.** Their constructors and input checks are unchanged, so pipelines still build.
  - pirn-health (32): genomics `BAMSortIndexer`, `Bowtie2Aligner`, `BWAAligner`, `BulkATACSeqProcessor`, `CNVDetector`, `ExpressionQuantifier`, `GeneSetEnrichmentRunner`, `MethylationArrayProcessor`, `PharmacogenomicScorer`, `SingleCellClusterer`, `SnpEffAnnotator`, `STARAligner`, `StructuralVariantDetector`; mri `AtlasAligner`, `BIDSConverter`, `BrainAgeEstimator`, `CorticalThicknessEstimator`, `DTIPreprocessor`, `SpatialNormalizer`, `TaskFMRIModeler`, `VBMMorphometryAnalyzer`, `WhiteMatterAnalyzer`; eeg_meg `ArtifactRemover`, `EEGMontageApplier`, `SourceLocalizer`; pathology `CellDetector`, `CellSegmenter`, `MitosisCounter`, `TumorMicrobiotaClassifier`; clinical `OMOPCDMMapper`, `ReadmissionRiskScorer`.
  - pirn-ml: `Evaluator._score` and `Trainer.process` are hooks a subclass implements; the bases raise. Also `Explainer`, `FairnessAudit`, `EnsembleBuilder`, `Predictor`, `Encoder`, `Imputer`, `Scaler`, `PolynomialFeatures`, `EmbeddingExtractor`, `ImageEmbeddingExtractor`; the 11 `specializations/evaluation` analyzers; `ConceptDriftDetector`, `DataDriftDetector`, `DriftMonitor`, `PredictionDriftMonitor`, `LIMEExplainer`, `SHAPExplainer`, `CanaryDeployer`, `BatchInferencePipeline`; `HyperbandTuner`; the 10 `specializations/feature_engineering` manifest knots; the A/B significance step and the holdout-feature step of `FullTrainDeployPipeline` and `ContinuousTrainingPipeline`. Pipelines built from these raise when run.
  - pirn-oilgas (31): geospatial `CoordinateSystemTransformer`; integrity `CorrosionRateEstimator`, `PigRunDataProcessor`; production `ArtificialLiftOptimizer`, `DowntimeEventClassifier`, `ProductionTestValidator`, `SeparatorTestProcessor`, `WellTestAnalyzer`; reservoir `MaterialBalanceCalculator`, `RelativePermeabilityModeler`, `MonteCarloSimulator`, `EclipseSmspecParser`, `ReservesEstimationPipeline`, `PressureTransientAnalyzer`; seismic `MigrationProcessor`, `StackProcessor`, `NmoCorrection`, `StaticCorrection`, `SubvolumeExtractor`, `CmpGatherExtractor`, `SegyHeaderParser`, `VelocityAnalyzer`, `SeismicAttributeCalculator`, `FaultDetector`, `FrequencyDecomposer`, `HorizonPicker`, `AcousticImpedanceInverter`; well `CasingDesignEvaluator`, `DirectionalDrillingPlanner`, `LogNormalizer`. The seismic knots that need trace samples now take `SegyPayload` instead of `SegyVolume`.
  - pirn-data: `HudiTable.scan` with `snapshot_id` or `as_of_timestamp` (time travel) raises instead of returning current data labelled as the snapshot.
- **Breaking: unsupported options raise instead of running something else.** pirn-ml `HyperparamSearch` `bayesian`; `ModelSerializer` artifact formats other than `json` (including the default `joblib`); `Sampler` `stratify_column`. pirn-health `PathologyStainNormalizer` `vahadane`; `IntensityNormalizer` `whitestripe`/`fcm`; `ImageRegistrar` `syn`; `FunctionalConnectivityExtractor` `tangent` and confound regression; `ConnectivityAnalyzer` methods other than `plv`; `TimeFrequencyDecomposer` other than `morlet`; `PowerSpectrumEstimator` other than `welch`; `ECGRPeakDetector` other than `pan_tompkins`; `EstimandAlignedAnalyzer` `hypothetical`, `while-on-treatment`, `principal-stratum`. pirn-oilgas `VelocityModelBuilder` `kriging`/`natural_neighbor`; `WaterSaturationCalculator` `indonesia`/`waxman_smits`.
- **Breaking: missing or invalid data raises instead of a default.** pirn-health `SurvivalAnalysisPipeline` (no HR=1.0 fallback; a missing covariate is a `ValueError`), `ClinicalNLPExtractor` (non-JSON reply), `CoherenceAnalyzer` (channel names must be `ch<index>`), `FASTQQualityController`, `LabResultNormalizer` (unknown unit pair), `RegionOfInterestExtractor` (empty label), `SpirometryAnalyzer` (no fixed `predicted_fvc_pct`), `HeartRateVariabilityAnalyzer`, `GlucoseMonitorProcessor`, `DifferentialExpressionAnalyzer` (fewer than 2 samples per group), `PathologyFeatureExtractor` (per-tile mitosis counts required), `PathologyStainNormalizer` (`reinhard` requires `reference_stain_matrix`). pirn-oilgas `VelocityModelBuilder` (no 2000 m/s default), `PermeabilityEstimator` (no Swi default), `PetrophysicalEvaluator` (no Sw=1.0 when `RT` is missing), `WallThicknessAnalyzer` (a run with no readings no longer passes), `ProductionAllocationEngine` (zero test total), `SphericalDivergenceGain` (missing two-way time), `Scope1EmissionsReporter` (unknown gas).
- **Now implemented.** pirn-ml `TrainTestSplit` and `Sampler` (seeded, disjoint row selections), `AblationStudyPipeline` arms (each leaves its group's columns out), `WalkForwardValidator` windows, the time-series splitters' row ranges. pirn-health `StepCounter` uses `threshold`; `AdapterTrimmer` applies `quality_cutoff`; z-score `IntensityNormalizer`; `LesionSegmenter` runs nnU-Net v2 (`nnUNetv2_predict -d <dataset> -c <configuration>`; `model_name` is replaced by `dataset` and `configuration`); `NIfTIConverter` names and checks its output. pirn-oilgas `SeismicQcCheck` enforces `max_amplitude`; `GasChromatographyAnalyzer` computes gross heating value and specific gravity from GPA 2145 component properties (they were constants); `Scope1EmissionsReporter` converts each gas with its own density from molar mass (every gas used methane's).
- **Breaking: field-specific parameters are inputs, not constants** (pirn-oilgas). `PetrophysicalEvaluator` requires `rw`, `gr_clean`, `gr_shale`; Archie `a`, `m`, `n` and the matrix and fluid densities are inputs defaulting to the documented conventions (1, 2, 2, 2.65, 1.0). `WaterSaturationCalculator` requires `shale_resistivity` for `simandoux`. `WellborePetrophysicsWorkflow` requires `gr_clean` and `gr_shale`. `EnergyEfficiencyKpiCalculator` requires `baseline_kwh_per_boe`.
- **`DatasetManifest.row_indices` is a `RowSelection`** (pirn-ml): positions packed as int64 bytes, hashed and audited as a count plus a SHA-256 digest. For a 1M-row partition, hashing the manifest takes 7.6 ms instead of 8.4 s, memory is 8 MB instead of 40 MB, and the history audit entry is 267 bytes instead of 7.9 MB. The k-fold validators report `fold_test_row_selection` (count and digest per fold) instead of `fold_test_row_indices`.
- **pirn-agents.** `ClaimVerification` takes a required `min_score`: a claim is supported only when the top hit's `score` reaches it, and a store whose hits carry no score raises `ValueError` (it used to count any hit as support). `FactClaimVerifier` and `FactCheck` require `min_score` too, and `ClaimSupport` requires its `supported` verdict. `CodeAgent` returns a `CodeResult` whose frame reports `lint_warnings` and `tests_run` (always `False`: no test runner exists) instead of hiding skipped tests in token usage.
- **Removed:** pirn-ml `ABTestDeployer` (use `ABTestPipeline`) and `ImageEncoderExtractor` (use `ImageEmbeddingExtractor`); pirn-health `PathwayEnricher` (use `GeneSetEnrichmentRunner`); pirn-oilgas `SeismicToWellTieWorkflow` (it performed no tie) and `WellLocationProjector` (use `CoordinateSystemTransformer`), the `_is_stub` flag and the stub-count test. **Renamed:** pirn-health `MultiOmicsIntegrator` → `MultiOmicsFeatureMerger`; `AdapterTrimmer` `n_trimmed` → `n_discarded`. **Inputs removed** (they were never used): `ADaMDatasetBuilder.target_dataset`, `SDTMDomainValidator.domain`, `FunctionalConnectivityExtractor.atlas`. `LOINCMapper`, `RxNormNormalizer` and `SnomedCTNormalizer` return `None` for an unmapped name instead of `""`.

#### The convention gate covers tests, examples and tooling (PIR-872)
CI and the pre-commit hook now run `scripts/check_conventions.py` and `scripts/check_no_caps_constants.py` over `packages examples scripts`. Until now CI passed package source only, so 1,488 suppressions in test code without a rule or reason, and 177 findings in `examples/`, never failed a build. Test code stays exempt from the six structural layout rules (decision 2 on PIR-872).

- **Test suppressions name the rule and say why.** Every `# type: ignore[...]` in the seven test trees was checked against pyright (standard mode, ignores disabled). 174 suppressed nothing and are deleted. The other 983 are `# pyright: ignore[<rule pyright reports>]  # <reason>`.
- **Optional-dependency checks need no suppression.** The 264 `try: import X  # noqa: F401` skip guards in tests are `importlib.util.find_spec("X")` checks. A dependency that is installed but fails to import now fails its test instead of skipping it.
- **`assertRaises(Exception)` asserts the real type.** 18 of the 21 `noqa: B017` sites in pirn-core tests assert the exception the code raises. The other three keep the suppression with a reason.
- **Examples are packages.** Each single-file example under `examples/` is a directory with one class per file, a runner class and a `__main__.py`. Run them with `python -m examples.<dir>.<name>`; `examples/README.md` lists every command. `explore_pipelines.py` is `python -m examples.explore_pipelines`. `PromotionGate` in the ML evaluation example is `PromotionDecider`, since it is not a `Gate`.
- **The pipeline explorer finds builders on runner classes.** `TapestryGraphScanner` also calls a `build_tapestry` (or other builder name) declared as a static or class method on a class the scanned file defines. It names the graph after the package when the file sits in one with a `__main__.py`, so the explorer lists the examples under the same names as before.

#### Every dispatcher honours `Dispatcher` and declares its capacity
`RayDispatcher`, `DaskDispatcher` and `CeleryDispatcher` now subclass `Dispatcher`, so code typed against the base, such as `MapAgent`, accepts them. `Dispatcher` has a new `capacity` property: an `int` the dispatcher enforces, or `None` when it has no cap of its own or a cluster decides. `ThreadDispatcher()` now declares its pool size: it resolves `max_workers` at construction to `ThreadDispatcher.default_max_workers()`, the size `ThreadPoolExecutor` would pick, `min(32, cpus + 4)`, and reports it as `max_workers` and `capacity`. `Dispatcher.shutdown()` is now async and idempotent on every dispatcher, so `ThreadDispatcher.shutdown()` and `RayDispatcher.shutdown()` must be awaited. A run's `ConcurrencyLimits` do not reach an inner run started on a Ray, Dask or Celery worker, and the docs now say so (PIR-850).

#### pyright and the CI jobs read one declaration of what CI installs (PIR-847)
Each package's pyright now resolves imports against `packages/<pkg>/.venv` instead of the workspace-root `.venv`, which nothing kept in step with CI. A missing extra there had let pyright pass a type error CI rejected. `scripts/workspace_packages.py` is now the only declaration of the extras, linter pins, pytest plugins and companion extras that `Dockerfile.ci` and the CI jobs install.

#### A `Payload` hashes by its data as well as its frame; the engine hashes each value once per run (PIR-884, PIR-886)

`ContentHasher.hash(payload)` used to see only the payload's audit view — the frame — so two payloads with equal frames and different data hashed equal. The engine keys its `DataStore` by that hash and replay serves by it, so a replay (or any read by hash) could hand a knot another knot's array.

- **Breaking: recordings made before this change do not replay against it.** Every payload hash changes, as do the hashes of arrays, dataframes, `Ok` values and ints wider than 2000 bits. A `ReplaySession` over an older run raises `ReplayMismatchError` at the first such value; re-record. Payloads pickled by an older pirn still load and hash.
- **Hash identity is separate from the audit view.** `Payload.__pirn_canonical__` returns the payload type, the metadata and `ContentHasher.content_digest(data)`. `_pirn_audit_dict` is unchanged and still the frame alone, so persisted run history (PIR-878) stays small.
- **`ContentHasher.content_digest(value)`** (new) identifies a value by content: a `__pirn_canonical__` hook first, dataclasses and pydantic models field by field (not by audit view; a dataclass with state outside its fields, an unset `init=False` field, or a model with private attributes is digested from its pickle instead), a leaf with no canonical form by its pickle (protocol 5, buffers hashed in place), `UnhashableValueError` if it does not pickle either. A payload whose data has no content form falls back to its per-instance identity token, so it never hashes equal to another payload. A type whose `__getstate__`/`__reduce__` drops state digests equal to an instance differing only in that state: give it a `__pirn_canonical__`.
- **Arrays and dataframes have a canonical form** (`pirn.core.columnar_canonicaliser.ColumnarCanonicaliser`): numpy arrays and scalars by dtype, shape and a SHA-256 tree digest of their C-order bytes (`pirn.core.array_digester.ArrayDigester`: fixed 8 MiB leaves hashed on a small thread pool, so the layout of the array and the number of cores never change the digest); pandas, polars and Arrow frames, series and arrays column by column (a pandas nullable or Arrow-backed numeric column as values plus null mask, never through a float cast; a categorical by codes plus categories and order). The value's type is part of the form, so `np.matrix` and an ndarray, a numpy scalar and a 0-d array, an Arrow `Table` and a `RecordBatch` hash differently. `DataFrame.attrs` is not part of it. Before, each hashed to the `sha256:unhashable:<type>` sentinel, so every raw array output of a run shared one `DataStore` key. Nothing is imported: a value can only be a numpy array if numpy is already loaded.
- **Huge ints hash.** An `int` wider than 2000 bits is encoded `{"__bigint__": "<hex>"}`; `ContentHasher.hash(10**5000)` used to raise `ValueError` from `json.dumps` (CPython's decimal digit limit). Ints up to 2000 bits keep their hash.
- **`Ok.__pirn_canonical__`** hashes the wrapped value by content (`{"__ok__": <value hash>}`), so a `RECEIVE_ERRORS` child's input hash tells two payloads apart.
- **Each value is hashed once per emission.** `pirn.engine.run_value_hashes.RunValueHashes` is an identity-keyed cache that lives for one run and holds a strong reference to every value it hashed (the values `results` already keeps), so an `id()` cannot be reused within the run (PIR-852). A knot's output is always hashed fresh (`hash_output`, which also resets an emitted payload's cached digest), because a knot may mutate an input and return it; the lineage row and every child's input hash — including a `RECEIVE_ERRORS` child's `Ok` and a skipped child's recomputed parent hashes — then come from the cache. A knot that returns its input unchanged therefore costs one re-hash. A value with no canonical form is never keyed by the shared `sha256:unhashable:<type>` sentinel: the engine falls back to `content_digest`, then to a token unique to the value. Input hashes are taken before transport materialization, so a non-inline transport's read-back copy is not re-hashed. `LineageRecorder.record_lineage` takes a required `value_hashes=`.
- **A payload caches its data digest** on first hash. A payload is immutable after construction: mutating `data` in place after it was hashed leaves a stale identity (documented on `Payload`). `copy`, `deepcopy` and `pickle` drop the cached digest, so a copy recomputes its own.

#### Every history backend records any output as an audit view; resume reads typed values from the `DataStore` (PIR-878)

A run whose outputs had no JSON form failed `record_run` after all its work was done, losing its lineage: `ConversationPayload` on SQLite (`TypeError`) and DuckDB (`PydanticSerializationError`), a numpy array on all three backends, non-UTF-8 bytes on DuckDB and Postgres. Replay was never the problem — it serves values from `DataStore.get(lineage.output_hash)` — but `RunState.from_chain` read `turn.outputs` from history and silently dropped every `SessionMessage` after a persistent round trip.

- `pirn/backends/base/run_record_json.py` — `RunRecordJson.dumps(record)`: the one JSON form SQLite, DuckDB and Postgres write for a `RunResult` and its `KnotLineage` rows. A record whose values all have a JSON form is written byte for byte as `model_dump_json()` writes it (`exclude`, aliases, serialisers and computed fields honoured; `Z` datetimes, `PT5S` durations, compact separators) — DuckDB and Postgres already wrote that; SQLite's rows change from `json.dumps` spacing and `+00:00` to it. Only values in open fields (`Any`/`object`/dataclass-typed, e.g. `RunResult.outputs`, `KnotLineage.extra`) are rewritten first: an opaque value becomes `{"__pirn_audit__": "<module.qualname>", "view": <_pirn_audit_dict()>}`, bytes `{"__bytes_b64__": ...}`, a numpy scalar its `.item()`, an int too wide to read back and anything else without a JSON form `{"__pirn_value__": "<module.qualname>"}` (plus `shape`/`dtype`) — never the value. A NUL is written as the literal text `\u0000` (Postgres `JSONB` rejected it), a lone surrogate backslash-escaped (it used to record and then make `get_run` raise). It never raises; a record pydantic cannot write takes a field-by-field walk with the same rules. The async backends encode in a worker thread. A read-back `RunResult.outputs` from a persistent backend is an audit view; typed values come from `DataStore.get(lineage.output_hash)`.
- `InMemoryHistory(round_trip=True)` (default `InMemoryHistory.default_round_trip`, `False`) stores each run as its `RunRecordJson` form read back, exactly like a persistent backend. The pirn-core and pirn-agents test suites turn it on for every in-memory history.
- `RunState.from_chain` is `async` and takes `data_store=`; it reads each turn's typed values by lineage `output_hash` and raises the new `pirn_agents.sessions.turn_value_unavailable_error.TurnValueUnavailableError` (a `PirnError`, `LookupError`) when the store no longer holds one. `RunResumer` takes a `data_store` input.
- Removed: `SQLiteHistory._json_default` / `SQLiteHistory._model_to_json` (replacement: `RunRecordJson.dumps`). DuckDB and Postgres no longer call `model_dump_json()`; bytes they used to write as a UTF-8 string are now `{"__bytes_b64__": ...}` like SQLite's.

#### Every value a knot hands back is a `Payload[Frame, Data]` (PIR-874)

ADR agents-speaks-core WS6b, enforced by `tests/types/test_types_are_payload_or_frame.py`: a value crossing a knot boundary carries a frame describing its lineage, not just its data. The ratchet found 32 `pirn_agents` types returned bare by 47 knots. Eight are not values and are now recognised by shape — a vended collaborator (a `PirnOpaqueValue` with an `async` method: `LLMProvider`, `MemoryStore`, `EmbeddingProvider`, `SqlConnector`, `SearchBackend`) and a loop's state (the `S` of a `LoopSubTapestry[S]`, read off the loops' own generic parameters). The other 24 are converted, following the PIR-868 pattern: run-level facts in a `<Name>Frame`, the produced value as `data`, constructors keeping their named fields, fields read back as `metadata.<field>` / `.data`.

- **Converted types** (frame → data): `DocumentOutcome` (counts, error → source id), `RaptorTree` (hash, counts, reused → root), `CascadeOutcome` (chosen, succeeded, escalated, attempted, decisions, confidence → value), `FailoverResult` (succeeded, chosen, attempts → value), `JudgeVerdict` (score → feedback), `ReflexionEvaluation` (success → feedback), `EvalCaseResult` (item id, passed, detail → metrics), `EntityProfile` (key, provenance, updated at, sessions → fields), `RankedMemory` (score, relevance, recency, importance → record), `BatchItemResult` (index, key, attempts, latency → outcome), `Plan` (rationale → steps), `AssembledContext` (total tokens, evicted → kept), `CompactionResult` (triggered, token counts, summary, evicted → retained), `LatsNode` (value, depth → trajectory).
- **Message windows**: `MessageParser`, `ConversationBuffer`, `SessionSummarizer`, `WorkingMemoryWindowWriter`, `ConversationMemoryPruner`, `GraphContextBuilder`, `InputMessageScrubber` and `ReActStepAccumulator` return the existing `ConversationPayload` instead of a bare tuple. The ReAct chain threads it end to end — `ContextBuilder`, `ReActStepAccumulator` and `ReActResponseExtractor` take it as input and `derive` from it, so the frame travels the unrolled loop instead of being rebuilt empty each step.
- **Records that stay records, wrapped by their producer** (`ToolCall`, `ToolResult`, `GraphNode`, `GraphNeighbor`, `Subgraph`, `RouteCandidate`, `ContextItem`, `RunState`, and the pydantic decode model now named `ExtractedGraph`): `RoutedToolCall` (`ToolRouter` → `ToolExecutor`), `ValidatedToolCall`, `ToolCallBatch` / `ToolResultBatch` (the ReWoo chain: `ReWooPlanner` → `ParallelToolExecutor` → `ReWooSynthesizer`), `WorkerInvocation` returns the existing `WorkerTaskResult`, `CandidateRouting` (`CandidateRouter` → `FallbackChain`), `SeedLookup` / `NodeExpansion` / `TraversalResult` (graph traversal; `HybridGraphRetriever` takes the result), `ExtractionResult(Payload[ExtractionFrame, ExtractedGraph])`, `ThreadContext`, `ResumedRun` (`RunResumer` never returns `None` now — absence is `data is None`).
- Consumers of every converted type read `.metadata.<field>` / `.data`; no property re-exposes an old field. A knot input is `Knot | X` at construction, so none of this is visible to pyright — the cost shows only when a run resolves a parent.

### Security

#### Transports and the Celery dispatcher verify before they unpickle (PIR-872)
`FilesystemTransport`, `ValkeyTransport` and `ObjectStoreTransport` read pickles back from storage other parties can write, and `CeleryDispatcher` sent pickles through its broker. Both were remote-code-execution sinks.

- **Transports.** Every serialising transport now writes one frame: type name, serialiser name, key and body, all under one HMAC. On read it checks, in this order, that the frame is signed, that the signature verifies, and that the key and type tag match. Only then does it deserialise. Anything else raises the new `TransportIntegrityError`.
- **Breaking: signers required.** `ValkeyTransport`, `ObjectStoreTransport` and `FilesystemTransport(base_dir=...)` require `signer=` (for example `Signer.from_env()`). `allow_unsigned=True` also needs `PIRN_ALLOW_UNSIGNED=1` and logs a warning, the same contract the data stores already follow.
- **Private directory.** `FilesystemTransport()` with no `base_dir` uses a private 0700 directory owned by the current user. It is checked at every run, and needs no key.
- **`SmartTransport`'s default bulk transport** uses that private directory instead of the shared, predictable `/tmp/pirn-smart`.
- **Breaking: Celery.** `CeleryDispatcher` and `register_worker_task` take `signer=`, using the same key on the driver and its workers. Tasks and results are HMAC-signed, and the app accepts no other content type.
- **Breaking: no pickle fallback.** `SerializerRegistry.get_by_type_name` raises for an unknown type name instead of falling back to pickle. The writer records the serialiser in the signed frame. This also fixes object-dtype arrays, which were decoded with the `.npy` serialiser.
- **Breaking: wire format.** The transport wire format changed. A Valkey `write_over` slot written by an older version must be rewritten before it can be read.

#### History backends no longer write `CredentialRef` secrets in plaintext (PIR-878, PIR-888)

`CredentialRef` is an opaque frozen dataclass whose audit view is redacted, but pydantic's inference for an `Any`-typed field (`RunResult.outputs`, `KnotLineage.extra`, a user model's `Any` field) expands a dataclass field by field — so DuckDB and Postgres (`model_dump_json()`) and SQLite (`dataclasses.asdict`) wrote the raw `secret` into the `runs`/`lineage` `payload_json` of every run whose outputs held one, as `{"secret": "<raw>"}`. `RunRecordJson` writes the opaque value's audit view instead, wherever it sits (directly, in a model, in a dataclass, in a container). This stops new writes; databases recorded before it still hold the secrets (see the next entry to scrub them).

#### Emitters no longer send any opaque value's hidden fields; `pirn-scrub-history` removes `CredentialRef` secrets from existing databases (PIR-888)

- **Not only credentials.** The pre-#401 bug, and the emitter bug below, wrote every opaque value (`PirnOpaqueValue`) that is a dataclass or pydantic model field by field, so whatever its audit view deliberately leaves out was written too: a `CredentialRef`'s `secret`, and pirn-health's `ClinicalRecord` / `GenomicsRecord` / `ClinicalTrialRecord` `patient_id`. The history fix (#401) and the emitter fixes here cover every opaque type. The scrub tool recognises only the `CredentialRef` shape: **a clean scan does NOT mean a history holds no PHI** — its report says so on every run. A type-aware scrub is PIR-889.
- **Emitters.** `LogEmitter(with_payload=True)` (`pirn_payload`), `KafkaEmitter`, `ValKeyEmitter` and `WebhookEmitter` serialised every status event, lineage record and run result with `model_dump_json()`, so the hidden fields went to the log, the topic, the channel or the HTTP body; `LogEmitter` also put a status event's live `extra` values on the log record. All four now send the `RunRecordJson` form (byte-identical to before for ordinary values), and `pirn_extra` is `RunRecordJson.encode`-d. `OpenTelemetryEmitter` wrote a non-primitive status `extra` value as `str(value)` — redacted for a `CredentialRef`, but every field of any other opaque dataclass — and now writes the JSON of its `RunRecordJson.encode` form. Audited and not affected: the tapestry stores' `config_json` (`KnotConfig` has no open serialised field; literal config values are only hashed) and fields typed with the opaque class. The `pirn-explore` HTML re-renders lineage `extra` from a SQLite history: it is clean once the history is scrubbed, but `pirn_explorer.html` files written before that keep the secrets — delete or regenerate them.
- **Affected:** builds of `main` from `c6d6bc21` (2026-07-08, when `CredentialRef` was added) to `f00b724b` for SQLite, DuckDB and Postgres history; every build before this change for the emitters. No PyPI release: the newest published `pirn-core`/`pirn-agents` (0.10.0, 2026-07-05) predates `CredentialRef`. TestPyPI, though, has public PR dev builds across the affected range (`0.11.<PR>.devN`, up to `0.11.405.dev717`).
- **Detect:** `pirn-scrub-history {sqlite,duckdb,postgres} TARGET` — a read-only dry run (SQLite `mode=ro`, DuckDB `read_only=True`, Postgres a `READ ONLY` transaction, no row locks) listing every row and JSON path that holds a leaked credential, with counts. Exit `1` means leaks found and nothing else; `2` means the target could not be scrubbed (not a history, locked, or a driver error), with no DSN or password in the message. SQL recipes for each backend are in `docs/guides/credential-history-scrub.md`.
- **Scrub:** the same command with `--apply` (or `SQLiteHistorySecretScrubber` / `DuckDBHistorySecretScrubber` / `PostgresHistorySecretScrubber` in `pirn.security.history_scrub`, each with `run(apply=...)`). It replaces each JSON object whose only key is `"secret"` with a string value — the shape every backend wrote — by the audit view `RunRecordJson` writes today, in one transaction per database, rewriting only matched rows; it is idempotent. SQLite: `locking_mode=EXCLUSIVE` (refused while any other connection has the file open), then `VACUUM` and a checked `wal_checkpoint(TRUNCATE)` — an incomplete checkpoint is an error. DuckDB: the symlink target is resolved, a hard-linked file is refused, and the database is copied into a fresh file (mode, owner and group kept; `fsync`-ed with its directory) that replaces the original. Postgres: run `VACUUM (FULL) runs, lineage` afterwards. This removes the old bytes from the **database file**; the replaced DuckDB file's unlinked inode, filesystem and SSD remanence, backups, WAL archives and emitter sinks are out of scope — rotate any credential that passed through a recorded run.

### Fixed

#### SCD types 1, 2 and 7 refuse a batch that would duplicate a natural key (PIR-904)
`ScdType1`, `ScdType2` and `ScdType7` check the keys they inserted, inside the transaction, as the other batched loaders already did. If one natural key would end up on two current rows, they raise `ValueError` and nothing is written. That happens when the database treats two source keys as equal, for example under a case-insensitive collation or type coercion. `ScdType1` and `ScdType7` also inserted an exact duplicate key twice when a batch repeated it; they now refuse that too. The check adds about 3–4 ms to a 2,000-row batch.

#### `DlisFormat` decodes
It called `dlisio.dlis(...)`, which is a module, so every decode raised `TypeError`. It now uses `dlis.load`.
#### Deep or cyclic values no longer abort a run; hashing streams
- A knot returning a value nested deeper than the recursion limit aborted the run with `RecursionError`. `ContentHasher` now walks containers iteratively, so the run succeeds.
- A cyclic value is reported as unhashable instead of crashing.
- Canonical JSON streams into SHA-256 instead of being built whole. Hashing 32 MiB of bytes takes 20 ms and no extra memory, instead of 388 ms and a 208 MiB peak.
- Conversation hashing is linear in turns: 800 turns take 0.24 s instead of 13.5 s.

#### `InputMessageScrubber` keeps multimodal blocks
It rebuilt each message from its text and dropped `AgentMessage.blocks`, so images, audio, files and tool results were lost. Blocks are now kept. The text inside them (text, alt text, transcripts, file names and tool-result bodies) is redacted and checked against the deny patterns, so a message whose blocks contain denied content is now rejected.

#### `PartitionedOverwrite` replaces a partition atomically
It deleted the partition and then inserted rows one by one outside a transaction, so a failed insert left the partition deleted or half loaded. The delete and the batched insert now run in one transaction.

#### `MemorySearchRetriever` rejects a store that is not a `MemoryStore`
`process()` raises `TypeError` for a non-`MemoryStore` `store`. It used to check only `top_k`, so a wrong store failed later inside the search call. Its test had been passing only because it also left out `top_k`.

#### SCD Type 2 versions a change to a date or decimal column
In row-hash mode (`row_hash_column`), `ScdType2` hashed every row holding a `datetime`, `date` or `Decimal` to one shared value, so a change to such a row was never versioned and the knot still reported success. Rows are now hashed by the new `pirn_data.row_hasher.RowHasher`, which encodes those types exactly and raises `UnhashableValueError` on a value it cannot encode. Rows of plain values keep their stored hash; a row holding one of those types is versioned once on the next run. `ReconciliationDiff` uses the same hasher in place of a `"|"`-joined MD5. `ScdType2` now raises `ValueError` for a batch holding two rows for one primary key, which used to leave the key with two current versions (PIR-898).

#### pirn-health records show a keyed pseudonym, not a plain hash of the ID
The audit views of `RawEEG`, `ClinicalTrialRecord` and `GenomicsRecord` carried an unsalted hash of the subject or sample ID, which a reader of run history could reverse by hashing candidate IDs. They now carry `PhiHasher.lineage_pseudonym(id)`, an HMAC keyed by the new `PIRN_HEALTH_PHI_SALT` environment variable. When the variable is unset, each process uses a random key and logs a warning: nothing leaks, but a recording of these records does not replay in another process. Set the variable to the same value everywhere a deployment records and replays. Hashes of these records change (PIR-899).

#### Message-window knots take the `ConversationPayload` they hand each other
Wiring one message-window knot into the next failed input validation at run time ("Input should be an instance of Sequence"): the producers return a `ConversationPayload`, but the consumers still declared a sequence of `AgentMessage`. **Breaking:** `InputMessageScrubber`, `InputGuardrailCheck`, `ConversationMemoryPruner`, `MultiTurnContextAssembler`, `TokenCountKnot`, `SessionSummarizer`, `SemanticFactExtractor`, `SemanticMemoryPipeline`, `EpisodicEpisodeWriter`, `EpisodicMemoryPipeline` and `ReActLoop` now take `messages` as a `ConversationPayload` only, and `ConversationBuffer` takes `history` as a `ConversationPayload` or `None`; a bare list or tuple of messages is rejected when the knot is constructed, so wrap it as `ConversationPayload([...])`. The builder's `.input(...)` still accepts a string or a sequence of messages and now also a `ConversationPayload`; its seed parameter is typed `ConversationPayload`, so a value bound through `RunRequest.parameters` must be one. Knots that return a window now derive it from the one they received, so `session_id`, `turn_id` and `extra` survive downstream, and `truncated` is set when the pruner, the buffer or the summarizer drops or summarises a message. `WorkingMemoryWindowWriter` frames its window with its `session_id` and a `truncated` flag it keeps in the stored record (PIR-897).

#### A mapping in a model binds each connector to its key
A pydantic model holding a mapping of connectors, such as `{"x": db_a, "y": db_b}`, hashed the same as one holding `{"x": db_b, "y": db_a}`, so replay could serve one connector's recording to the other. The same mapping built in another insertion order also hashed differently. Each connector in a mapping, or in a model's extra fields, is now recorded with its key, sorted the way the dump sorts keys. Hashes of models that hold connectors inside a mapping change once (PIR-895).

#### A pandas frame is pickled when pyarrow is missing
With pandas installed but not pyarrow, as `pirn-ml[ml]` installs, every store that serializes values aborted the run on a `DataFrame` with an `ImportError`. The native Arrow format now declines the frame, which is pickled instead (PIR-896).

#### Wide, flat graphs no longer cost quadratic time before a knot runs (PIR-854)
`Shed.topological_order` re-sorted its whole ready list every time it took a knot, so a graph with many knots ready at once spent O(n²) time ordering them: 2.6 s of a 16,000-knot run and 99 s of a 64,000-knot run. The ready set is now a heap. The order is exactly the same, so lineage, exceptions, skips and outputs are reported in the same order as before. A 64,000-knot flat run drops from 118 s to 15 s.

#### A run no longer blocks the event loop to read the git commit
`RunContext` ran `git rev-parse --short HEAD` synchronously on every run, including every nested run and loop iteration. The engine now gets the commit from `VcsCommitResolver`, which runs git on a worker thread once per process and working directory, then reuses the answer. `runtime_info["vcs_commit"]` is recorded as before, and is `""` when it cannot be read. If running git raises, the warning is now logged once per process rather than on every run. `RunContext` takes the commit as a required `vcs_commit` keyword argument.

#### Eight timing-sensitive tests wait on events instead of fixed sleeps
Tests in the file-tail source, knot cancellation, retry backoff, trigger cancellation, cross-loop admission, mid-run extension, webhook close and emitter suites used to sleep a guessed interval before acting. On a slow runner that could lose the file-tail test's lines, or let a test pass without exercising its code. Each now waits on an event or condition set by the code under test.

#### A connector inside a pydantic model literal hashes by its identity; replay no longer serves one connector's recording to another (PIR-853)

`ContentHasher.hash` honoured `__pirn_canonical__` for a value passed directly or in a plain list, tuple, set or dict, but hashed a pydantic model through `model_dump`, which renders such a value as its audit view. Two connectors of one class share an audit view, so `Settings(connector=a)` and `Settings(connector=b)` hashed alike, and replay served the recording made with `a` to a run configured with `b`. The same held in a nested model, a `deque`, a stdlib or pydantic dataclass field, model extras, and an opaque wrapper whose audit view embeds a connector's.

- **A model's hash adds the identities its dump leaves out.** When a model holds a value with `__pirn_canonical__` anywhere in its fields, its hashed form gains a `"hooked"` list of those values' canonical forms. A model that holds none hashes exactly as before, so existing recordings of such models still replay. A field whose `field_serializer` or `PlainSerializer`/`WrapSerializer` decides its form, or that is excluded from the dump, is left to its serializer.
- `pirn/core/identity_field_plan.py` — `IdentityFieldPlan` decides once per model or dataclass class, from its annotations, which fields can hold such a value (`Any`, `object`, opaque and hook-bearing classes, bare containers, and models or dataclasses that reach one). A model of plain data, e.g. `Row(id: int, name: str, tags: list[str])`, is never walked.
- `pirn/core/hooked_value_collector.py` — `HookedValueCollector` walks those fields. Leaf types are classified once per type, and trees of builtin dicts, lists and tuples are cleared level by level in C before any per-element Python runs. With no hook-bearing value present the hash costs about 2% more for 100k floats in an `Any` field, about 5% more for 5000 JSON-like rows in a `list[dict[str, Any]]` field and about 9% more for a 200-deep chain of `child: Any` models; a model with concrete field types costs nothing measurable.
- **No object address stands in for an identity.** A model holding a value whose only rendering is a `repr` carrying its address (`<Foo object at 0x...>`, a function, a lock) now hashes to the `sha256:unhashable:<Model>` sentinel, or raises `UnhashableValueError` with `strict=True`, as the value does on its own. Before, it hashed by that `repr`, so an object allocated at a freed object's address matched it. Replay now refuses such a knot instead of matching it. A numpy array or dataframe inside a model now hashes by its canonical form, not by its `repr`, which elides the middle of a large array.

#### `PostgresStore` and `ValKeyStore` keep and report their background registrations (PIR-872)

`register()` called inside a running event loop writes the knot in a background task. `PostgresStore` dropped that task (`asyncio.ensure_future` with nothing holding it), so it could be garbage-collected mid-write, `close()` did not wait for it, and a failed write was lost. `ValKeyStore` held its tasks but `close()` discarded their exceptions (`gather(..., return_exceptions=True)`).

- `pirn/backends/base/pending_registrations.py` — `PendingRegistrations` holds each task until it settles. It logs a failure at ERROR when it happens, and `drain()` raises it. It logs a cancelled write at WARNING, with the knot id: when `asyncio.run` shuts the loop down, the knot stays registered in-process but is never persisted. Both stores use it.
- `close(*, drain_timeout=30.0)` on either store waits for pending registrations, including any registered while it waits. It raises the new `pirn.exceptions.knot_registration_error.KnotRegistrationError` (a `PirnError`) if any did not persist:
  - `knot_ids` / `failures` list the writes that raised, and `__cause__` is the first failure;
  - `unfinished_knot_ids` lists writes still running at the timeout (these are cancelled) or running on another event loop.

  The listener and pool/client are released either way. Cancelling `close()` itself, for example with `wait_for(store.close(), 5)`, leaves the writes running and held, so a later `close()` still reports them.
- `PostgresStore.register()` raises `DuplicateKnotError` for a different instance under a used id from inside a running loop too. It used to overwrite the first knot silently.

### Added

#### Per-knot value retention and verified recompute on replay (PIR-885)
`KnotConfig(value_retention=ValueRetentionMode.RECOMPUTE)` keeps a knot's output out of the `DataStore`, and every built-in store accepts `max_value_bytes=N` to decline larger values. `DataStore.put` now returns whether it stored the value. Lineage still records the output hash and marks the value as not stored (`KnotLineage.value_stored`), and every history backend persists the marker (SQLite and Postgres schema version 5). On replay, such a knot is re-executed on its replayed inputs and served only if its output hashes to the recorded value; otherwise `ReplayMismatchError` names it as nondeterministic. The setting does not change `knot_config_hash`. Serialising stores now write numpy arrays as `.npy` and pyarrow, polars and pandas frames as Arrow IPC instead of pickle, with signing unchanged and older pickled values still readable.

#### Operator-declared replay identity for live resources (PIR-851)
A live resource can now be given a replay identity by the operator with `resource.declare_identity("prod-db@v3")`. This covers SQL connectors, memory stores, search backends, MCP clients, sandbox executors, LLM providers and every `ConnectorBase`. The resource then hashes by its class and that string, so tool calls recorded in one process replay in another that declares the same identity, and refuse when the identity differs. An undeclared resource still hashes by its per-instance token and refuses to replay in another process, as before. The operator owns the claim: pirn can't check that two resources declared alike hold the same data. The identity must be a short name. Anything shaped like userinfo is refused, and so is any identity that contains the resource's credential. `McpTool` and `AgentTool` are now content-identified, so they replay when every resource they hold is declared. The mechanism lives in core, in `pirn.core.declarable_resource.DeclarableResource`.

#### Local environments that match CI, and a check that they do (PIR-847)
Local virtual environments can now be built to match CI and checked against it. `python3 scripts/sync_dev_env.py <pkg>` creates `packages/<pkg>/.venv` with what CI installs: every extra the package's CI image bakes, this checkout's wheels for its other pirn packages, and the pinned ruff, pyright and pytest plugins. It names any extra that cannot be built on the host instead of skipping it. `python3 scripts/check_dev_env.py <pkg>` fails, offline and in under a second, when the venv is missing an extra or a dependency of one; it also runs as the `dev-env-parity` pre-commit hook. `docs/contributing/local-gate.md` documents the local gate and how to run it in the CI image instead.

#### `Knot._annotation_imports` — optional-engine types without an import-time engine (PIR-872)

- `pirn/core/annotation_import.py` — `AnnotationImport(module, extra, package="pirn-core", attribute=None)`. A knot imports an optional engine only under `if TYPE_CHECKING:` and declares each name its `process()` annotations use in `_annotation_imports: ClassVar[Mapping[str, AnnotationImport]]` (inherited and merged down the MRO). `Knot` resolves the mapping through `OptionalDependency.require` the first time the class's hints are needed (construction, `input_annotations()`, `input_json_schema()`), never at module import, and caches it per class: validation matches an eager import and a missing engine raises the package's install hint at construction.
- `Knot | T` scalar coercion is resolved on first construction instead of at class creation, with the same namespace; an unresolvable annotation warns then.
- `pirn-data`: every tier-engine module (`frames/{datafusion,duckdb,pandas,polars,pyarrow}`, `lazy/{dask,ibis,ray}`) imports its engine only under `TYPE_CHECKING` and every tier-engine knot declares it, so `import pirn_data` / `import pirn_ml` load no optional engine.

#### `NestedRunKnot` — nested runs from a plain knot (PIR-872)

- `pirn/nodes/nested_run_knot.py` — `NestedRunKnot(Knot)`: a knot whose `process()` awaits `self._run_inner(inner)` for as many inner runs as its work needs and returns its own value. It is the machinery `SubTapestry` used to own — the construction-time capture of the enclosing history/emitters/value plane, `_run_inner`, the `_inner_dispatcher` / `_inner_concurrency` / `_inner_admission_observers` / `_make_inner_tapestry` hooks, `_nesting_key`, `_inner_failures_reach_sink`, slot-free admission and the `concurrency_group` refusal — moved out from under the sink-returning contract. `SubTapestry` is now `SubTapestry(NestedRunKnot)` and adds only that contract; its behaviour is unchanged.
- Every inner run is recorded on the knot's lineage row by `_run_inner` itself (success or failure): `extra["inner_run_id"]` / `inner_knot_count` / `inner_failures` for the latest run, and `extra["inner_run_ids"]` in start order once there is more than one. `Tapestry.run(_inner_run_ordinal=)` (internal, passed by `_run_inner`) lets an inherited replay posture serve the n-th inner run from the n-th recording instead of always the last one.
- `pirn-agents`: `RaptorAssembler` is `Assembler, NestedRunKnot`; each tree level's cluster summaries run as one `RaptorSummary` knot per cluster under an `Aggregator` (own lineage row, `Result` and admission per LLM call, clusters summarized concurrently), with the dedup short-circuit and the single final upsert unchanged. `RaptorAssembler._summarize` moved to `RaptorSummary._summarize`.

#### `RunEval` on the engine; eval determinism is core replay (PIR-872)

- `RunEval.run` runs one `EvalCase` knot per dataset item (target call, metric scoring, threshold check) under `KnotConfig(concurrency_group="eval_items")` + `ConcurrencyLimits`, joined by an `Aggregator` into the `EvalReport` — same report, dataset order preserved. It gained `history=`, `data_store=`, `run_id=` and `replay=`; a replay is refused when the items, thresholds, metric names or the *code* of the target or any metric differ (bytecode, constants, names, defaults, closure values, a partial's bound arguments; a C builtin falls back to `module.qualname`); a failed item raises the new `pirn_agents.exceptions.eval_run_error.EvalRunError` (a `PirnError` carrying the run) instead of the target's own exception escaping `asyncio.gather`.
- `ToolTestHarness.run_tool` (and the instance `run`) drives a call through `Tapestry.run` — approval gate included — instead of `ToolFactory.run_call`'s bare-call path.

#### A `Check` names the skip reason its `Gate` propagates (PIR-872)

- `Check.skip_reason: ClassVar[str | None]` (default `None`). A `Gate` closed by a check that names one records that reason as its own `skip_reason` instead of `"gate_closed"`, and returns `Skipped(reason=..., propagates=True)`.
- `Skipped.propagates: bool = False`. Under `SKIP_IF_PARENT_FAILED` a knot with no `Err` parent whose skipped parents all propagate one shared reason records that reason (and propagates it on) instead of `"parent_failed_or_skipped"`; anything else keeps the generic reason. The lineage row carries `extra["skip_propagates"]`, so a replayed skip propagates the same way.
- `pirn-agents`: `ToolApprovalCheck.skip_reason = "approval_denied"`, so a denied tool call's gate row and tool-knot row both say `approval_denied`. `ToolResult.from_result` lost its `gated=` argument (the reason now arrives on the `Skipped` itself) and renders a skip's reason with underscores read as spaces (`"call skipped: approval denied"`, `"call skipped: gate closed"`); the `gated` plumbing in `ToolInvocation`, `ParallelToolExecutor`, `ParallelToolCaller`, `ToolChain` and `ReActStepExecutor` is deleted.

#### `KnotRetryPolicy.run` — the core retry schedule below the knot boundary (PIR-872)

`pirn.core.knot_retry_policy.KnotRetryPolicy.run(attempt, *, call_id=, retry_on=, retry_after_hint=, sleep=, rng=)` awaits a zero-argument attempt under the same `should_retry` / `delay_before_retry` decision `GovernedDispatch` applies to a knot (over an `ExceptionRecord` built from the live exception), for calls that are not knot dispatches — an HTTP POST, an embedding batch, a session reconnect. `retry_on` / `retry_after_hint` narrow the policy with live-exception checks (an `isinstance`, a `Retry-After` attribute); a cancellation is never retried.

#### Inner runs inherit the execution plane (ADR agents-speaks-core, WS0b)

- `pirn/core/execution_plane.py` — `ExecutionPlane`: the dispatcher, admission gate + `ConcurrencyLimits`, admission observers, replay posture and identity resolver a run executes under. `Tapestry.run` publishes it for the run's duration (`ExecutionPlane.current()`) and every `SubTapestry` inner run / `LoopSubTapestry` iteration inherits whatever its own tapestry did not name. The gate is inherited **by identity**, so `max_in_flight` and group caps are one budget across the run tree (PIR-841 slice 3).
- Container knots are slot-free: `Knot._holds_admission_slot` (`False` on `SubTapestry` and loop iterations), `AdmissionTicket.held`; the `ReadyQueue` admits them without the gate, so a container can never deadlock on a slot its own leaves need. A `SubTapestry` with a `concurrency_group` now raises `ValueError` at construction.
- `LimitedAdmissionGate` is thread-safe (lock-guarded counters, waiters woken on their own loop) for inner runs under `ThreadDispatcher`, and tracks tickets by identity rather than knot id. The engine wakes on a shared-gate release while it has refused knots queued, not only on its own completions.
- `SubTapestry._run_inner(dispatcher=, concurrency=, admission_observers=)` and the overridable `_inner_dispatcher()` / `_inner_concurrency()` / `_inner_admission_observers()` hooks are the per-container overrides. `Engine._gate_for` is now public `Engine.gate_for`.

#### Per-item streaming from a fan-out (ADR agents-speaks-core, WS0b)

- `Emitter.on_knot_result(knot_id, result, lineage)` — a new no-op-default hook the engine awaits the moment a knot settles, inside the admission loop and before the knot's children are released, with the full `Ok` / `Err` / `Skipped` (the `Err`'s `ExceptionRecord` already re-registered against the run) and the `KnotLineage` row. Knots resolved without dispatch (skipped, missing parent) stream through it too. `EmitterFanout.emit_knot_result` delivers it under the run's `EmitterErrorPolicy`; an emitter without the method is skipped. `LineageRecorder.record_lineage` now returns the record it stashed.

#### Latest lineage by knot id (ADR agents-speaks-core, WS0b)

- `RunHistory.query_latest_lineage_by_knot_id(knot_id) -> KnotLineage | None` — the most recently finished lineage row for a stable knot id (by `finished_at`), on the base interface and the in-memory, SQLite, DuckDB and Postgres stores, pinned by the backend conformance suite. The keyed-identity lookup ("what did this knot last produce?") agents' memory recall and resume-after-crash key on.

#### pirn-agents on the WS0b seams

- `MapAgent` no longer assigns its inner tapestry's private `_concurrency` / `_dispatcher` / `_admission_observers` (`_apply_run_settings` is gone); it overrides `SubTapestry._inner_dispatcher` / `_inner_concurrency` / `_inner_admission_observers` instead, and `tests/core_seams/test_execution_plane_reach_through.py` ratchets the reach-through inventory at empty.
- `MapAgent.run()` yields each `BatchItemResult` the instant its item settles again (resumed items first, then completion order), via the new `BatchItemStreamer` emitter over `Emitter.on_knot_result`; the streamed result carries the item's attempt count and latency from its lineage row. Closing the stream early or cancelling its consumer cancels the run.

#### `@tool` decorator and scalar auto-coercion

- `pirn/domains/agents/tool_decorator.py` — `@tool` decorator converts any sync or async function into a `FunctionTool` (a `Tool` subclass). Name is taken from the function name, description from the first docstring paragraph, and `parameters_schema` from type annotations. Both `Optional[T]` and `list[T]` annotations are handled. Import via `from pirn.domains.agents import tool, FunctionTool`.
- `pirn/core/knot.py` — Framework-level scalar auto-coercion: constructor parameters typed `Knot | T` (or `Union[Knot, T]`) now automatically wrap plain scalars in a `Parameter` node at construction time. The auto-created `Parameter` self-registers in the active `Tapestry` and participates in lineage tracking. Pydantic adapters for those parameters are built against `T` (not `Knot | T`) so validation works correctly at runtime.

#### LoopSubTapestry — iterative, feedback-driven sub-pipelines

`pirn/nodes/loop_sub_tapestry.py` — `LoopSubTapestry[S]` is a `SubTapestry` variant for pipelines where the number of steps is not known ahead of time: LLM agent loops, convergence-driven training, conversational turns. Implement two methods:

- `step(state: S) -> tuple[Tapestry, S] | None` — plan the next iteration or terminate.
- `fold(state: S, result: RunResult) -> S` — integrate an iteration's result into state.

Each iteration is registered as a real `IterationChainKnot` in the inner tapestry's extensible run, making every step visible in run history and the explorer's drill-down. Zero-iteration loops (where `step` returns `None` immediately) are handled without exception. See `docs/guides/agentic-loops.md`.

#### Assembler / Disassembler pattern — Phases 1–5

Codifies and implements the bridge between pirn's connector layer (raw bytes / rows) and domain knots (typed `Payload` subclasses).

**Core:**
- `pirn/core/assembler.py` — thin `Assembler(Knot)` marker base class.
- `pirn/core/disassembler.py` — thin `Disassembler(Knot)` marker base class.
- `docs/contributing/assembler-disassembler-pattern.md` — convention reference.

**Signal domain:** `SignalObjectStoreAssembler`; `Signal/Spectrum/WaveletObjectStoreDisassembler`.  
**Oil & Gas domain:** `Las/Segy/ScadaDatabase/MudLog/WellCompletionObjectStoreAssembler`; `Las/SegyObjectStoreDisassembler`.  
**Health domain:** `Eeg/Meg/DicomPacs/WsiObjectStore/FhirPatientAssembler`; `Eeg/Meg/Dicom/WsiObjectStoreDisassembler`.  
**ML domain:** `TrainedModelObjectStoreAssembler`; `TrainedModel/Dataset/DataSplit ObjectStoreDisassembler`, `EvalReportDatabaseDisassembler`.

Eleven ingestor knots deleted (they collapsed I/O and assembly into one step, making them untestable and non-reusable): `AudioFileIngestor`, `LasFileIngester`, `SegyFileIngester`, `ScadaHistorianIngester`, `MudLoggingIngester`, `WellCompletionIngester`, `EEGRawIngestor`, `MegRawIngestor`, `DICOMIngestor`, `WsiTileExtractor`, `FhirPatientIngestor`.

#### Optional-dependency skip guards — 159 test files

All 159 unit test files that exercise optional-dependency code now wrap imports in `try/except ImportError as _e: raise unittest.SkipTest(...)` guards. Tests run against a minimal install (no optional deps) without collection errors; they run fully when deps are installed.

#### lance 1.x API migration

`pirn/domains/data/specialized/lance/` updated to the lance 1.x API:
- `arrow_to_lance_sink.py`: `from lance.dataset import write_dataset` (replaces `lance.write_dataset`).
- `lance_source.py`: `from lance.dataset import LanceDataset as _LanceDataset` (replaces `lance.dataset(path)` callable).
- `pyproject.toml`: `lance` optional extra corrected from `pylance>=0.18` (VS Code extension) to `lance>=1.0` (LanceDB library).

### Changed

#### A cancelled fan-out, and a cancelled listener, wind down instead of running on (PIR-849)

A cancellation of the task running a knot already propagates out of
`Knot.__call__`, the `Map`/`ZipMap`/`DictMap` fan-out and
`SubTapestry.__call__` rather than being recorded as an `Err` (PIR-849). Two
places still swallowed or outran it:

- **The fan-out's join.** `asyncio.wait` does not cancel what it was waiting
  on when the waiter is cancelled, so a cancelled fan-out re-raised at once
  and left every element it had started orphaned on the loop, running
  `process()` to completion after the run had already raised. `Knot` now
  cancels the elements and awaits them before the cancellation leaves the
  knot, the same contract the engine's abort path keeps for the knots it has
  in flight. The join itself is now one done-callback per element
  (`Knot._join_fan_out`) rather than `asyncio.wait(…, FIRST_EXCEPTION)`, which
  counts a failure only for a future that is *not* cancelled and so ignored an
  element whose own `process()` raised `CancelledError` until every sibling had
  run to the end. Such an element is now the fan-out's failure immediately,
  recorded as `Err(CancelledError)` exactly as a lone knot's self-raise is, and
  its siblings are cancelled. A callback per element also keeps the join a
  single pass: re-entering `asyncio.wait` per completion re-registers a callback
  on everything still pending, O(n²) churn on the event-loop thread (0.37 s of
  CPU for 2000 elements finishing one per tick, against 0.07 s).
- **The pub/sub listeners.** `PostgresStore._listen` and
  `ValKeyStore._listen_loop` caught their own `CancelledError` and returned
  normally, so a cancelled listener task completed as if it had finished its
  work. The cleanup still runs in `finally`; the cancellation now reaches the
  task. `ValKeyStore.close`, which cancels the task itself, is the one place
  that still absorbs it.

#### No production code falls back to a test stub (PIR-873)

Four modules caught the `ImportError` from their optional backend and carried on
with a substitute. Each now lets the install hint out, and the fake that kept the
tests offline lives in the test that needs it.

| Deleted name | Replacement |
|---|---|
| `pirn/connectors/streaming/rabbitmq_plain_message.py::RabbitMQPlainMessage` | a fake `aio_pika` module in `tests/unit/domains/connectors/streaming/test_rabbitmq_broker.py` |
| `pirn/connectors/streaming/azure_servicebus_stub_message.py::AzureServiceBusStubMessage` | a fake `azure.servicebus` module in `test_azure_servicebus_broker.py` |
| `pirn/connectors/databases/bigquery_stub_job_config.py::BigqueryStubJobConfig` | a fake `google.cloud.bigquery` module in `test_bigquery_pool.py` |
| `BrainVisionFormat._decode_fallback` (with `_parse_vhdr`, `_parse_channel_names`) | a fake `mne` module in `test_brainvision_format.py` |

The first three would have handed a live broker or BigQuery client an object its
SDK cannot read, reported as a vendor error far from the cause.
`BrainVisionFormat`'s second decoder was worse than useless: `mne` applies each
channel's `Resolution` factor and unit so records carry volts, while the
header-only parser returned raw ADC integers, and nothing in the records said
which had run — the same file decoded to different numbers depending on what
happened to be installed.

#### Scientific formats refuse instead of losing data quietly (PIR-873)

- `BidsDatasetFormat` gains `validate=` (default `False`). `_validate_bids_if_available`
  is deleted: it skipped silently when `pybids` was absent, called
  `BIDSLayout(validate=False)` — which turns the standard's own checks off, so it
  validated nothing even when `pybids` was installed — and downgraded a layout
  failure to a `RuntimeWarning`. `validate=True` requires the `bids` extra
  (naming the install hint), runs `BIDSLayout(validate=True)`, and raises
  `ValueError` on a dataset that does not satisfy the standard. Its test module
  no longer skips wholesale for a missing `pybids`, which is how a validator that
  validated nothing went unnoticed.
- `FitsFormat` decode raises instead of reporting `data: None` for an HDU whose
  array cannot be serialised — `None` is also how it says "this HDU has no
  data", so the loss was invisible. Encode raises on a header key that is not a
  string instead of dropping the card. New helpers `_hdu_data_bytes` and
  `_writable_header_cards` carry the rules, and need no `astropy` to test.
- `SegyFormat` encode raises instead of substituting zeros for a non-bytes
  payload, zero-padding a short trace, truncating a long one, dropping a
  trailing partial sample, or dropping a trace-header field it could not coerce
  (SEG-Y traces are fixed length, so a ragged record stream wrote a file that
  looked valid and was not the data handed in). New helpers `_trace_samples` and
  `_header_updates` carry the rules, and need no `segyio` to test.

#### `AdvisoryFileLock` — the abandoned-run sweep fails safe (PIR-873)

`pirn/core/transport/advisory_file_lock.py` — `AdvisoryFileLock.acquire` /
`release` / `is_held`, `fcntl.flock` on POSIX and `msvcrt.locking` on Windows,
taken out of `FilesystemTransport`'s three inline `import fcntl` blocks.

`is_held` gates a `shutil.rmtree`, so every answer it cannot prove is **"held"**.
`FilesystemTransport._is_lock_held` used to return `False` — "safe to delete" —
when `import fcntl` failed (every Windows run) and when opening the lock file
raised `OSError`, so `sweep_abandoned` could delete the run directory of a
process still writing into it. `_acquire_lock`'s silent `except ImportError:
pass` is likewise gone: a run that could not be marked is logged, and the sweeper
declines to touch it rather than assuming it is dead.

`typings/msvcrt/__init__.pyi` declares the byte-range locking subset
unconditionally — typeshed gates every `msvcrt` symbol behind
`sys.platform == "win32"`, so the Windows branch was unverifiable on a Linux
checker, which is every machine here.

#### Airbyte OAuth2 client-credentials exchange implemented (PIR-873)

`AirbyteConfig` documented a `client_id` / `client_secret` pair the connector
then refused with "OAuth2 exchange not yet implemented". `AirbyteClient` now
performs Airbyte Cloud's client-credentials grant (`POST
{base_url}/applications/token`) on first use when no `access_token` is
configured, on the same pooled client, unauthenticated, once per client. The
token is never written back onto the frozen config.

#### Every connector refusal is a typed `PirnError` (PIR-873)

The 54 `raise RuntimeError(...)` sites in `pirn-core` are gone. A caller could
only catch them by catching every programming error alongside them; each now
raises the exception that says what went wrong, and every one still subclasses
`RuntimeError`, so an existing `except RuntimeError` handler keeps working.

| Refusal | Now raises |
|---|---|
| a config field the call needs is unset (`base_url`, `api_key`, `target_path`, the query a paging adapter pages over) — 24 sites across `bi_catalog/`, `observability/`, `saas/`, `messaging/` | `ConnectorConfigError` |
| no live connection to serve the statement — 17 sites in `document/` and `timeseries/` pools, via the new `DatabaseConnectionPool._not_connected_error` | `ConnectorClosedError` |
| the call is wrong for the object (`DatabaseTransaction.close`, a nested `transaction()`, a statement issued on a pool inside its own scope) | `ConnectorUsageError` (new) |
| an installed backend cannot do it (a `pyedflib` with no PHI-redaction setter, an injected client with no request entry-point) | `BackendCapabilityError` (new) |
| `Err.unwrap()` / `Skipped.unwrap()` | `ResultUnwrapError` (new) |
| the synthetic failure a `REQUIRE_ALL_PARENTS` knot records | `RequiredParentMissingError` (new) |
| `Signer.test_signer()` called outside a test/CI env | `PirnConfigError` |

`ConnectorConfigError`'s contract widens to cover "a config is present but
missing the field this call needs", which is what most of those sites are.

Three of the removed `RuntimeError`s were unreachable narrowing guards and were
deleted rather than retyped: `CsvFormat` and `XlsxFormat` narrow their headerless
column names once at construction, and `CompressedFileFormat` now keeps one
`_codec_types` mapping that both the constructor's validation and `_load_codec`
read, so a codec accepted by one and unknown to the other is unexpressible (the
`_supported_codecs` frozenset is gone).

`MixpanelClient` and `AmplitudeClient` check their config *before* importing
their SDK, and `AmplitudeClient.request` builds its client before its event, so
a missing `api_key` reports itself instead of an install hint for a dependency
that would not have helped.

#### Remaining engine-bypass sites closed (PIR-867)

The last standing entries in `tests/specializations/base/test_no_engine_bypass.py`'s bypass ratchet — `AWAITS_CHILD_PROCESS`, `LOOP_AWAITS_LLM_OR_TOOL_CALL`, and `USES_ASYNCIO_GATHER` — are now empty; `AWAITS_INVOKE` names a new sanctioned vending knot instead of the pipeline it used to flag. See `packages/pirn-core/docs/FRAMEWORK_REFERENCE.md` ("Control-flow vocabulary" and "Scheduling and concurrency") for the per-site detail.

- `retrieval/graph_rag/hybrid_graph_retriever.py::HybridGraphRetriever` wires its graph-traversal knot as a genuine upstream parent instead of awaiting its `process()` directly; its constructor no longer takes `store`/`budget`/`start_ids`/`direction`/`edge_types` — those now belong to the `GraphTraversal` knot passed in as `traversal=`.
- `ChunkTranslator` and `FactClaimVerifier` fan independent per-item work (one chunk's translation, one claim's search) out into per-item knots joined by an `Aggregator`; `PlanExecutor` wires a `LoopSubTapestry` instead, since each step's prompt depends on every prior step's result. All three knots' `process()` now returns the sink of an inner pipeline rather than the computed value directly.
- `retrieval/hybrid_retriever.py::HybridRetriever` becomes a `SubTapestry` wiring its dense and lexical arms as two knots into an `Aggregator`, in place of a hand-rolled `asyncio.gather`. `specializations/document_processing/chunk_embedder_store.py::ChunkEmbedderStore` and `ingestion_runner.py::IngestionRunner` do the same for their per-chunk writes and per-document ETL; `IngestionRunner`'s bounded concurrency is now a `ConcurrencyLimits` group cap (`_inner_concurrency()`) instead of a held `asyncio.Semaphore`.
- `specializations/multi_agent/orchestrator_workers.py::OrchestratorWorkers` and its internal `WorkerInvocation` drop their own shared `asyncio.Semaphore` the same way — bounded concurrency is a `KnotConfig(concurrency_group=)` + `ConcurrencyLimits` group cap now, so the admission gate can see and steer it.
- `specializations/routing/attempt_tier.py::AttemptTier` no longer awaits `CascadeTier.invoke` directly: a new `_TierInvocation` knot makes the call, and `TierAttemptFold` (`error_policy=RECEIVE_ERRORS`) folds its outcome into the cascade's state. `AttemptTier` becomes an `AgentPipeline`. (PIR-872 then deleted `CascadeTier.invoke` and `_TierInvocation`: a tier is an `LLMChatCall` knot — see "Removed".)
- `rag/indexing/raptor_assembler.py` keeps its atomic read-check-transform-write cycle unchanged (the assembler-disassembler ETL exception); giving each level's summarization its own lineage row via `SubTapestry._run_inner` was evaluated and deferred — see the module docstring for why it does not fit without a fragile multiple-inheritance workaround.

#### Specialization results, document loader, and PromptCache onto core seams (ADR agents-speaks-core WS6b, PIR-868)

- **`AgentResult` family onto `Payload[Frame, D]`.** The 11 specialization-pattern
  result types (`EvaluatorOptimizerResult`, `LatsResult`,
  `OrchestratorWorkersResult`, `WorkerTaskResult`, `PlanReActResult`,
  `PromptChainResult`, `SimulationResult`, `ReflexionResult`, `ReWooResult`,
  `FallbackResult`, `SelfAskResult`) are now `Payload[<Frame>, D]` instead of
  plain frozen-dataclass `AgentResult` subclasses, mirroring `AgentResponse`/
  `ConversationPayload` (WS6b): each gets a new `*Frame` type carrying the
  run-level facts (iterations, scores, candidate ids, budgets) and `D` carries
  the answer/content. `AgentResult` itself is now a thin generic `Payload`
  base. Pre-ADR field names stay available as read-only properties, so every
  existing construction and attribute-access call site keeps compiling
  unchanged; a structural `__eq__` on `AgentResult` preserves value-equality
  expectations dropped by no longer being a dataclass.
- **Document loader split.** `specializations/document_processing/_document_loader.py`
  (an "ingestor" reading files/HTTP directly inside `process()`) is deleted
  per `docs/contributing/assembler-disassembler-pattern.md` and replaced by
  `DocumentSource` (a `Source` knot modeled on `ObjectStoreReadSource`: the
  guarded I/O, bytes out) and `DocumentAssembler` (a `pirn.core.assembler.Assembler`:
  bytes in, no I/O, UTF-8 decode). `DocumentIngestionPipeline`'s public
  constructor is unchanged; every SSRF/path-traversal guard is preserved
  unchanged in behaviour (still delegated to `DocumentSourceReader`).
- **`PromptCache` onto a core `DataStore`.** Entries move off a private
  `dict[str, CacheEntry]` onto a core `InMemoryDataStore` keyed by content
  hash, exactly like `SemanticResultCache`; the embedding index stays the
  plain `SimilarityIndex` resource. Because `DataStore` is async-only with no
  enumeration, `invalidate`/`purge_expired`/`__len__` are now
  `ainvalidate`/`apurge_expired`/`asize`; the previous synchronous names
  remain for one deprecation cycle as wrappers that bridge to the event loop
  (raising `RuntimeError` if called from inside one already running) and emit
  `DeprecationWarning`. The `max_entries` bound is now enforced by
  `InMemoryDataStore` (evicts the least-recently-*read* entry), not the
  previous first-inserted-wins policy.
#### Denied tool-call approval is `Skipped`, not `Err` (PIR-865)

A tool call whose `ToolPermissions.approval_required` is set and whose
`ApprovalHook` denies it now surfaces as a core `Skipped` all the way out —
the model is told the call was **skipped**, not that it failed.
`pirn_agents.agent.tool_approval_check.ToolApprovalCheck` (a core `Check`)
evaluates the same policy `ApprovalHook.authorize` always has, and
`ToolFactory.for_call` wires it behind a core `Gate` in front of the call
whenever the capability requires approval — the tool's own `process()` is
never invoked when the gate closes (behaviour-preserving for every
capability that does not require approval: nothing is wired for those at
all). Every execution site that builds a tool knot — `ToolFactory.for_call`
/ `run_call`, `ToolInvocation`, `ParallelToolExecutor`, `ParallelToolCaller`,
`ToolChain`, `ReActStepExecutor` — gained an `approval_hook` input threaded
through to `for_call`.

- **Breaking, by design:** a caller reading `ToolResult.status` for a denied
  call now sees the new `ToolStatus.SKIPPED` member instead of `ERROR`; the
  rendered message text also changed from `"skipped: <reason>"` to `"call
  skipped: <reason>"` (`"call skipped: approval denied"` specifically for a
  denied call; since PIR-872 that is the propagated `"approval_denied"`
  skip reason rendered readably, with no `gated=` argument). `ToolResult.to_result()`
  now round-trips a `SKIPPED` status back to a core `Skipped` instead of
  fabricating an `Err`.
- `ToolCallRejection` is unchanged and keeps its existing, narrower job: a
  call naming an unregistered tool, or whose arguments the declaration
  refuses, is still recorded as its own `Err` — that is a rejection, not an
  approval decision.
- Named `ToolApprovalCheck` rather than `ApprovalCheck`:
  `pirn_agents.specializations.human_in_the_loop.approval_check.ApprovalCheck`
  already holds that name for an unrelated seam (pausing a whole
  `AgentResponse` for human review).
- Lineage names the denial too (PIR-872): the gate's row and the tool knot's
  row record `"approval_denied"`, not `"gate_closed"` /
  `"parent_failed_or_skipped"` — see "A `Check` names the skip reason its
  `Gate` propagates" below.

#### `pirn-agents` hashing seams moved onto `pirn.core.hashing.content_hash` (ADR agents-speaks-core WS2 part 2)

`pirn_agents.builder.agent_knot_id_factory.AgentKnotIdFactory.derive` and
`pirn_agents.resilience.idempotency_key_assigner.IdempotencyKeyAssigner.assign`
now digest through `pirn.core.hashing.content_hash` instead of
`pirn_agents.serialization.canonical_json.CanonicalJson`. `content_hash` gained a
`strict=True` mode in the same change (raises `pirn.exceptions.unhashable_value_error.UnhashableValueError`
naming the innermost unhashable type instead of returning a best-effort sentinel).

- **Breaking, by design:** both outputs change value across the upgrade — the
  `sha256:`-prefixed digest `content_hash` emits IS the new format version, not
  an implementation detail.
- **`AgentKnotIdFactory.derive`** — acceptable at this package's current 0.x
  version: a generated knot id is a derived cache/lineage key, not data an
  operator persists across an upgrade boundary.
- **`IdempotencyKeyAssigner.assign`** — an operator-facing breaking change: an
  idempotency key sent to an external backend for retry dedup changes form, so
  **in-flight idempotent requests must be drained before/during the upgrade**
  or a retry that lands after it will double-apply. See "Idempotency keys"
  in `docs/domains/agents.md`.

#### Run-level and group concurrency limits (PIR-841, slice 2)

A run can now cap how many knots are in flight at once. `pirn/core/concurrency/concurrency_limits.py` adds `ConcurrencyLimits(max_in_flight=None, groups={})`, a frozen, serialisable value; limits are at least 1 and group names follow the knot id charset.

- **Where:** `RunRequest.concurrency` (per run) overrides `Tapestry(concurrency=...)` (default). `None` everywhere, or `ConcurrencyLimits()`, is unbounded, and uses the same lock-free gate as before.
- **Groups:** `KnotConfig(concurrency_group="openai")` puts a knot in a group; `ConcurrencyLimits(groups={"openai": 4})` lets at most four of them run at once, alongside any global cap. `concurrency_group` is excluded from `model_dump`, so `knot_config_hash` is unchanged and existing recordings still replay.
- **Undefined groups fail fast:** when the limits define any group, a knot in a group they do not define raises `UndefinedConcurrencyGroupError` (at run start, or at admission for a mid-run knot). Limits without groups ignore group tags. A defined group no knot uses emits `UnusedConcurrencyGroupWarning`.
- **Fairness:** `ReadyQueue` keeps one FIFO per group and a heap of group heads. A full group never blocks knots of other groups (no head-of-line blocking), and within a group knots start in readiness order. A full group is parked until its slot is released, so cost does not grow with the number of groups.
- **Serialisable:** `ConcurrencyLimits` (and a `RunRequest` carrying it) pickles and deep-copies; `groups` is a read-only `GroupLimits` mapping.
- **Known limitation:** `SubTapestry` / `LoopSubTapestry` hold one slot for their inner run's whole life until slice 3.
- **Slots always come back:** on success, failure, skip, cancellation and run abort. `pirn/engine/admission/limited_admission_gate.py` (`LimitedAdmissionGate`) refuses a double or foreign release with `AdmissionReleaseError`.
- **Unchanged under any limits:** outputs, lineage hashes, and the order of `lineage`, `exceptions`, `skipped` and `outputs`.
- **Not yet:** limits are not forwarded into `SubTapestry` / `LoopSubTapestry` inner runs (slice 3), and `Map` / `ZipMap` / `DictMap` elements are not admitted individually (slice 4).

#### Engine schedules knots through an admission queue (PIR-841, slice 1)

`pirn/engine/engine.py` no longer runs a graph in waves (dispatch every ready knot, wait for all of them, rescan for the next set). A knot now becomes ready the moment its own parents resolve and starts once the run's `AdmissionGate` admits it; the default `UnboundedAdmissionGate` admits everything, so no run is capped. New classes: `pirn/engine/scheduling/dependency_tracker.py` (`DependencyTracker`), `pirn/engine/scheduling/ready_queue.py` (`ReadyQueue`), and `pirn/engine/admission/` (`AdmissionGate`, `UnboundedAdmissionGate`, `AdmissionTicket`). There is no new public API yet.

- **Eager scheduling.** A child no longer waits for an unrelated slow sibling of its parent. Chains no longer pay an O(n²) ready-set rescan.
- **Unchanged:** outputs, every lineage hash, and the order of `RunResult.lineage`, `exceptions`, `skipped` and `outputs`. These are now sorted by `(level, dispatched, topological index)`, which reproduces the wave loop's order for any graph without mid-run registrations.
- **Changed order:** `RunResult.status_events` and live `on_status` delivery follow real transitions, so sibling knots' events interleave in the order the knots start and finish.
- **Fixed:** `KnotLineage.finished_at` is stamped when the knot finishes. Before, a fast knot listed after a slow sibling recorded the sibling's duration.
- **Mid-run extension:** registrations are merged each time a knot completes instead of between waves. A newcomer is ordered one level past the knot that registered it. A newcomer with no known registrar is reported after every knot with a known level, by registration sequence and then knot id. That covers registrations from a plain thread or external orchestrator, and every Postgres/ValKey delivery. This is a deliberate change from the wave loop, which placed such knots by whichever wave was running when they arrived.
- **Cancellation:** cancelling a run now cancels its in-flight knots, waits for their asyncio-side cleanup to finish, and raises `CancelledError` from `Tapestry.run`. Knots on worker threads are not interrupted. `streaming.run_stream` now re-raises that cancellation instead of passing it to `on_error`, matching `triggers.run_forever`. Before, the cancellation reached the one knot being awaited, `Knot.__call__` turned it into an `Err` (PIR-849), and the run returned a failed `RunResult`.

#### Agent control knots renamed

The four knots in `pirn/domains/agents/control/` were renamed to remove the misleading `Gate` suffix — `Gate` in pirn is a specific framework primitive (predicate pass-through → `Ok` or `Skipped`) and these knots do not extend it:

| Old name | New name |
|----------|----------|
| `SafetyGate` | `SafetyCheck` |
| `TerminationGate` | `TerminationCheck` |
| `ReflectionGate` | `ReflectionCheck` |
| `HandoffGate` | `HandoffCheck` |

Module paths updated accordingly (`safety_gate.py` → `safety_check.py`, etc.). The `ReActLoop`-internal `ReactTerminationGate` is similarly renamed to `ReactTerminationCheck`.

#### SubTapestry contract — `process()` returns `Knot`, not `RunResult`

`SubTapestry.process()` now returns the terminal `Knot` of the inner graph. The base class owns the `Tapestry()` context and calls `_run_inner` — subclasses must not open a `Tapestry()` context or call `_run_inner` directly. All existing SubTapestry subclasses (~90) have been migrated. The old contract raised `SubTapestryError` on inner failure; the new contract surfaces `Err` through the standard result chain.

Two new hooks on `SubTapestry` support specialised subclasses:
- `_extensible_inner_run: ClassVar[bool]` — when `True`, skips sink-registration validation and runs the inner tapestry in extensible mode.
- `_resolve_output_key(sink) -> str` — override to select which inner knot's output is surfaced as this SubTapestry's result.

---

### Removed

#### `HttpConnector`'s own retry loop (PIR-873)

| Removed name | Replacement |
|---|---|
| `HttpConnector(max_retries=)` | `HttpConnector(retry=KnotRetryPolicy(max_attempts=))` |
| `HttpConnector(backoff_base=)`, `HttpConnector(backoff_cap=)` | `KnotRetryPolicy(base_delay=, max_delay=, multiplier=, jitter=)` |
| `HttpConnector._delay_for` | `KnotRetryPolicy.delay_before_retry` |
| `HttpConnector._always_retry` (retried every exception) | `HttpConnector._is_transient` (a retryable status or an `httpx.TransportError`) |
| `HttpConnector._default_sleep` | `KnotRetryPolicy.run`'s own `asyncio.sleep` default |

`HttpConnector.request` now performs exactly one attempt and lets
`KnotRetryPolicy.run` schedule the rest, so an HTTP call backs off on the same
jittered, capped, `Retry-After`-aware schedule as a knot dispatch. Two new
narrowings come with it: only a method in `idempotent_methods` (new argument,
RFC 9110 §9.2.2 by default) is ever retried — a `POST` that times out is no
longer re-sent — and only a transient failure is. A retryable status that
outlives the budget is returned, not raised.

#### pirn-agents specializations: second names and stale seams (PIR-873)

| Removed name | Replacement |
|---|---|
| builder pattern name `rag` (a second spelling of `naive_rag`), `AgentPatternRegistry._aliases` | `.pattern("naive_rag")` / `callable: naive_rag` |
| `AgentPatternRegistry.canonical_names()` (existed only to exclude the alias) | `AgentPatternRegistry.pattern_names()` |

#### Per-package optional-import helpers, the `map_markers` module and `_Loader` (PIR-872)

Every optional backend is imported through `pirn.core.optional_dependency.OptionalDependency.require(module, extra=..., package="pirn-<pkg>")`; the install hint still names the package's own extra.

| Removed name | Replacement |
|---|---|
| `pirn_signal.signal_optional_dependency.SignalOptionalDependency.require(module, extra=)` | `OptionalDependency.require(module, extra=, package="pirn-signal")` |
| `pirn_health.health_optional_dependency.HealthOptionalDependency.require(module, extra=)` | `OptionalDependency.require(module, extra=, package="pirn-health")` |
| `pirn_data.data_optional_dependency.DataOptionalDependency.require(module, extra=)` | `OptionalDependency.require(module, extra=, package="pirn-data")` |
| `pirn_ml.ml_optional_dependency.MlOptionalDependency.require(module, extra=)` | `OptionalDependency.require(module, extra=, package="pirn-ml")` |
| `pirn_oilgas.oilgas_optional_import.OilgasOptionalImport.require(module, purpose)` | `OptionalDependency.require(module, extra="oilgas", package="pirn-oilgas")` |
| `pirn_agents._internal.optional_import.OptionalImport.require(extra, module)` | `OptionalDependency.require(module, extra=extra, package="pirn-agents")` |
| `pirn.nodes.map_markers` (`Map`, `ZipMap`, `DictMap`, `MapTypeError`) | `pirn.core.map.Map`, `pirn.core.zip_map.ZipMap`, `pirn.core.dict_map.DictMap`, `pirn.core.map_type_error.MapTypeError` |
| `pirn.check._loader._Loader` | `pirn.check.factory_spec_loader.FactorySpecLoader` |

#### Domain payload field-name alias properties (PIR-872)

Each domain `Payload` subclass exposed its `metadata` and `data` under a second, domain-specific property name. Those aliases are deleted; read `.metadata` / `.data`.

| Removed property | Read instead |
|---|---|
| `SignalPayload.frame`, `SpectrumPayload.frame`, `WaveletPayload.frame`, `SourcePayload.frame`, `FeaturePayload.frame` (pirn-signal) | `.metadata` |
| `HealthSignalPayload.frame`, `DICOMPayload.series`, `WSITilePayload.tile` (pirn-health) | `.metadata` |
| `DICOMPayload.dataset`, `WSITilePayload.pixels` (pirn-health) | `.data` |
| `DatasetPayload.manifest`, `DataSplitPayload.manifest`, `TrainedModelPayload.manifest`, `EvalReportPayload.report` (pirn-ml) | `.metadata` |
| `DatasetPayload.features`, `DataSplitPayload.arrays`, `TrainedModelPayload.estimator`, `EvalReportPayload.metrics` (pirn-ml) | `.data` |
| `LASPayload.las`, `SegyPayload.volume`, `ScadaPayload.series`, `DeviationSurveyPayload.survey`, `WellPath3DPayload.path` (pirn-oilgas) | `.metadata` |
| `LASPayload.curve_data`, `SegyPayload.traces`, `ScadaPayload.values`, `DeviationSurveyPayload.stations`, `WellPath3DPayload.points` (pirn-oilgas) | `.data` |

#### Type-checking and convention ratchets (PIR-872)

- `scripts/check_pyright_strict_list.py` and each package's `[tool.pyright] strict = [...]` list: every package sets `typeCheckingMode = "strict"` and `reportUnnecessaryIsInstance = "none"` in config, and the per-file `# pyright: reportUnnecessaryIsInstance=false` headers are gone.
- `scripts/conventions_baseline.json`, `scripts/caps_constants_baseline.json`, the `--baseline` / `--write-baseline` options of `check_conventions.py` and `check_no_caps_constants.py`, and `check_conventions.py`'s `_MODULE_LEVEL_FUNCTION_ALLOWLIST`: both gates fail on any finding.

#### Built-in prompt names that no longer matched their owner (PIR-872)

Seventeen `PromptBinding` names still named the module their class was split out of (or dropped the attribute's suffix). Each is now `<module path>.<attribute>` per `pirn_agents/prompt/PROMPTS.md`, with no alias; a prompt pack keyed on an old name must use the new one.

| Removed name | Name |
|---|---|
| `security.llm_injection_classifier.system_prompt` | `security.llm_injection_classifier.system_prompt_binding` |
| `specializations.chain_of_thought.tree_of_thought.expansion_system` | `specializations.chain_of_thought.expand_one_thought.expansion_system` |
| `specializations.chain_of_thought.tree_of_thought.scoring_system` | `specializations.chain_of_thought.score_candidate.scoring_system` |
| `specializations.document_processing._map_reduce_summariser.chunk_summary_system` | `specializations.document_processing.chunk_summariser.chunk_summary_system` |
| `specializations.document_processing._map_reduce_summariser.reduce_system` | `specializations.document_processing.summary_reducer.reduce_system` |
| `specializations.document_processing.chunk_translator.system_prompt` | `specializations.document_processing.chunk_translation.system_prompt` |
| `specializations.plan_and_execute.plan_executor.step_system` | `specializations.plan_and_execute.plan_step_call.step_system` |
| `specializations.rag.adaptive_rag_pipeline.decompose_prompt` | `specializations.rag.complex_rag_arm.decompose_prompt` |
| `specializations.rag.agentic_rag_pipeline.next_question_prompt` | `specializations.rag.follow_up_decision.next_question_prompt` |
| `specializations.rag.contextual_chunk_enricher.enrichment_prompt` | `specializations.rag.chunk_enricher.enrichment_prompt` |
| `specializations.rag.contextual_compressor.compression_prompt` | `specializations.rag.document_compressor.compression_prompt` |
| `specializations.rag.flare_active_rag_pipeline.generation_prompt` | `specializations.rag.flare_loop.generation_prompt` |
| `specializations.rag.flare_active_rag_pipeline.regeneration_prompt` | `specializations.rag.flare_regenerate_prompt_builder.regeneration_prompt` |
| `specializations.rag.indexing.raptor_assembler.summary_prompt` | `specializations.rag.indexing.raptor_summary.summary_prompt` |
| `specializations.rag.iterative_retriever.decide_prompt` | `specializations.rag.decide_follow_up.decide_prompt` |
| `specializations.rag.reranker.score_prompt` | `specializations.rag.document_relevance_scorer.score_prompt` |
| `tools.retrieval.rag_tool.system_prompt` | `tools.retrieval.rag_tool.system_prompt_binding` |

#### `Tool`'s knot-introspection wrappers (PIR-872)

- `Tool.framework_kwarg_names()`, `Tool.declared_input_schema(cls)`, `Tool.input_annotations(cls)` — `Knot` (pirn-core) answers "what does this knot class accept" itself: `knot_class.reserved_kwargs()`, `knot_class.declared_input_schema()`, `knot_class.input_annotations()` (all classmethods, next to `input_json_schema()`). `ToolFactory` and `AgentTool` read those.

#### Agents payload field-name alias properties (PIR-872)

Deleted outright; every caller, test and doc reads the canonical `Payload` access. Constructors keep their field names.

| Removed | Replacement |
|---|---|
| `AgentResponse.content` / `.frame` / `.tool_calls` / `.finish_reason` / `.usage` / `.cost` / `.model` / `.provider` | `.data` / `.metadata` / `.metadata.tool_calls` / `.metadata.finish_reason` / `.metadata.usage` / `.metadata.cost` / `.metadata.model` / `.metadata.provider` |
| `ConversationPayload.messages` / `.frame` / `.extra` | `.data` / `.metadata` / `.metadata.extra` |
| `MemoryRecord.id` / `.kind` / `.content` / `.tags` / `.provenance` / `.created_at` / `.importance` / `.last_accessed` | `.data.id` / `.data.kind` / `.data.content` / `.data.tags` / `.metadata` / `.metadata.created_at` / `.metadata.importance` / `.metadata.last_accessed` (`recency_anchor()` stays: it is derived) |
| `EvaluatorOptimizerResult.answer`, `ReflexionResult.answer`, `ReWooResult.answer`, `SelfAskResult.final_answer`, `PromptChainResult.final`, `PlanReActResult.final`, `SimulationResult.worst_case`, `LatsResult.best_trajectory`, `OrchestratorWorkersResult.results`, `WorkerTaskResult.result`, `FallbackResult.result` | `.data` |
| every other field property of those eleven results (`score`, `accepted`, `iterations`, `succeeded`, `attempts`, `plan`, `results`, `subquestions`, `subanswers`, `outputs`, `step_responses`, `best_case`, `neutral_case`, `best_value`, `nodes_expanded`, `budget_exhausted`, `total`, `task`, `chosen`, `attempted`, `skipped`) | `.metadata.<field>` |

`MemoryConsolidator` builds its consolidated record with `MemoryRecord.derive` (same fields as before).

#### Agents record/replay adapters and harness wrappers (PIR-872)

- `pirn_agents.evaluation.run_recorder.RunRecorder`, `null_run_recorder.NullRunRecorder`, `cassette_run_recorder.CassetteRunRecorder` and `RunEval.run(recorder=)` — an eval item is a knot: record with `RunEval.run(history=, data_store=, run_id=)`, replay with `RunEval.run(replay=ReplaySession.from_history(...))`.
- `pirn_agents.determinism.cassette_recorder.CassetteRecorder`, `cassette.Cassette`, `cassette_entry.CassetteEntry`, `interaction_kind.InteractionKind`, `recording_mode.RecordingMode`, `pirn_agents.exceptions.missing_cassette_entry_error.MissingCassetteEntryError` — `Tapestry.run(replay=ReplaySession(...))` (a missing recording raises core `ReplayMismatchError`).
- `ToolTestHarness.invoke` — `ToolTestHarness.run`. The module-level `make_stub_tool` / `assert_tool_schema` / `assert_schema_shape` / `invoke_tool` / `collect_tool_stream` wrappers — `ToolTestHarness.make_stub_tool` / `.assert_tool_schema` / `.assert_tool_schema_shape` / `.run_tool` / `.collect_tool_stream`.
- `ToolResult.from_result(gated=)` — the approval skip reason arrives on the `Skipped` itself.
- `RaptorAssembler._summarize` — `RaptorSummary._summarize`.

#### Agents specializations: pass-through knot deleted, helper knots named publicly (PIR-872)

- `pirn_agents.specializations.multi_agent._response_echo._ResponseEcho` — a knot that returned its input unchanged and had no caller left; `RoundRobinReview`'s final response is its real sink, `RoundRobinResponseExtractor`.
- The `_`-prefixed helper classes (and their `_*.py` modules, and each module's `PromptBinding` name prefix) the specialization patterns import across modules drop the underscore, so pyright strict accepts the imports without suppression: `_AnalysisStep` → `AnalysisStep`, `_AssembleOrchestratorWorkersResult` → `AssembleOrchestratorWorkersResult`, `_CandidateRejectedCheck` → `CandidateRejectedCheck`, `_ChunkEmbedderStore` → `ChunkEmbedderStore`, `_ChunkPositions` → `ChunkPositions`, `_ChunkStoreWrite` → `ChunkStoreWrite`, `_ChunkSummariser` → `ChunkSummariser`, `_ChunkTranslation` → `ChunkTranslation`, `_ChunkTranslator` → `ChunkTranslator`, `_CodeGenerator` → `CodeGenerator`, `_CodeLinter` → `CodeLinter`, `_CodeResponseFormatter` → `CodeResponseFormatter`, `_CombineExpansions` → `CombineExpansions`, `_ConstitutionalFilterLoop` → `ConstitutionalFilterLoop`, `_ConstitutionalResultExtractor` → `ConstitutionalResultExtractor`, `_ConstitutionalState` → `ConstitutionalState`, `_DocumentAssembler` → `DocumentAssembler`, `_DocumentChunker` → `DocumentChunker`, `_DocumentIngest` → `DocumentIngest`, `_DocumentOutcome` → `DocumentOutcome`, `_DocumentSource` → `DocumentSource`, `_DocumentSourceReader` → `DocumentSourceReader`, `_EvaluationFeedback` → `EvaluationFeedback`, `_EvaluatorOptimizerLoop` → `EvaluatorOptimizerLoop`, `_EvaluatorOptimizerResultBuilder` → `EvaluatorOptimizerResultBuilder`, `_EvaluatorOptimizerState` → `EvaluatorOptimizerState`, `_ExpandOneThought` → `ExpandOneThought`, `_IngestionRunner` → `IngestionRunner`, `_LatsResultExtractor` → `LatsResultExtractor`, `_LoadAndChunk` → `LoadAndChunk`, `_MajorityVote` → `MajorityVote`, `_OrchestratorResultNormalizer` → `OrchestratorResultNormalizer`, `_PlanExecutionResult` → `PlanExecutionResult`, `_PlanReActResultExtractor` → `PlanReActResultExtractor`, `_PlanStepCall` → `PlanStepCall`, `_PlanStepLoop` → `PlanStepLoop`, `_PlanStepState` → `PlanStepState`, `_PromptChainLoop` → `PromptChainLoop`, `_PromptChainResultExtractor` → `PromptChainResultExtractor`, `_PromptChainState` → `PromptChainState`, `_QALoadAndChunk` → `QALoadAndChunk`, `_QARetrieveAndAnswer` → `QARetrieveAndAnswer`, `_ReadWriteSQLExecutor` → `ReadWriteSQLExecutor`, `_ReflexionLoop` → `ReflexionLoop`, `_ReflexionResultExtractor` → `ReflexionResultExtractor`, `_ReflexionState` → `ReflexionState`, `_RepeatBeamForExpansion` → `RepeatBeamForExpansion`, `_ReviewerInvocation` → `ReviewerInvocation`, `_RoundRobinLoop` → `RoundRobinLoop`, `_RoundRobinResponseExtractor` → `RoundRobinResponseExtractor`, `_RoundRobinState` → `RoundRobinState`, `_SampleOnce` → `SampleOnce`, `_ScoreCandidate` → `ScoreCandidate`, `_SelfAskComposer` → `SelfAskComposer`, `_SelfAskLoop` → `SelfAskLoop`, `_SelfAskState` → `SelfAskState`, `_SelfConsistencyResult` → `SelfConsistencyResult`, `_ShouldReflectCheck` → `ShouldReflectCheck`, `_SQLExecutor` → `SQLExecutor`, `_SQLGenerator` → `SQLGenerator`, `_SQLResponseFormatter` → `SQLResponseFormatter`, `_SummaryReducer` → `SummaryReducer`, `_TopBeam` → `TopBeam`, `_TranslationLoadAndChunk` → `TranslationLoadAndChunk`, `_TreeOfThoughtResult` → `TreeOfThoughtResult`, `_WorkerInvocation` → `WorkerInvocation`.
- Each pattern knot's private `_extract_text` copy (thirteen identical bodies) — `pirn_agents.specializations.llm_response_text.LlmResponseText.extract`, which now also accepts a string first content block and a top-level `"text"` field.
- `DatabaseConnectionPool._reject_inline_interpolation` → `DatabaseConnectionPool.reject_inline_interpolation` (every core pool and test, agents' column-aware pools and `SQLExecutor`): the injection guard is called from outside the pool hierarchy by a caller that runs a statement on an acquired connection itself.
- `OrchestratorAgent`/`ParallelSpecialistFanOut` validate their specialist registry through `SpecialistHandle.by_name(specialists, owner=)`, which also refuses a non-string name or a non-`SubTapestry` specialist up front (`TypeError`). `NestedAuditValue` (`specializations/base/`) is the `PirnOpaqueValue` base whose `_audit_form`/`_audit_forms` fold nested opaque values into a frame's or result's audit dict; `AgentResult`, `PlanReActFrame`, `ReflexionFrame` and `ReWooFrame` derive from it.
- `ReActStepExecutor`'s observation assembler takes the tool call's `Ok | Err | Skipped` (it is wired with `RECEIVE_ERRORS`, so a bare value never reached it); `JsonLoader`, `ToolResultFormatter`, `ReActTerminationCheck` and `LlmResponseText` narrow decoded values with typed `TypeGuard`s, and the chain-of-thought and summariser fan-out knots declare the `Map`/`ZipMap` marker their constructors accept.

#### `pirn-agents` shadows of the core retry, timeout, nesting and check seams (PIR-872)

Deleted outright (no shims); every caller, test and doc moved in the same change.

| Removed | Replacement |
|---|---|
| `pirn_agents.llm.retry_policy.RetryPolicy` (`max_retries`, `backoff_delay`, `run`) | `pirn.core.knot_retry_policy.KnotRetryPolicy` — `KnotConfig(retry=)` on a knot, `KnotRetryPolicy.run(...)` below the knot boundary. `max_retries=n` is `max_attempts=n + 1`; the provider/embedding default `RetryPolicy()` is `KnotRetryPolicy(max_attempts=3)`. `BaseLLMProvider`/`HttpTransport`/`BaseEmbeddingProvider`/`HttpEmbeddingProvider`/`LocalEmbeddingProvider(retry_policy=)` and `IdempotentRetryPolicy(backoff=)` take a `KnotRetryPolicy`; the provider content identity names `max_attempts`. |
| `McpConnector(max_reconnect_attempts=, backoff_base=, backoff_cap=, jitter=)` | `McpConnector(reconnect=KnotRetryPolicy(max_attempts=5, base_delay=0.05, max_delay=2.0), rng=)` — the schedule is core's capped exponential backoff with full jitter (the additive-jitter formula is gone). |
| `pirn_agents.exceptions.tool_timeout_error.ToolTimeoutError` | `KnotConfig(timeout=)` → `Err(pirn.exceptions.knot_timeout_error.KnotTimeoutError)`. |
| `AgentRecursionError`, `AgentDepthExceededError`, `AgentCycleError` | `pirn.core.run_nesting.RunNesting` with `Tapestry(max_nesting_depth=)` → `NestingDepthExceededError` / `NestedRunCycleError`. |
| `pirn_agents.agent.agent_tool_context.AgentToolContext`, `current_agent_tool_context()`, `bind_agent_tool_context()` | Depth, run ids, path and cap: `RunNesting.current()`. The shared budget meter and pooled provider: `pirn_agents.agent.agent_tool_policy.AgentToolPolicy` (`meter`, `provider`, `bound()`/`current()`/`bind()`). |
| `pirn_agents.agent.agent_nesting_config.AgentNestingConfig` | The `max_depth=8` default on `AgentTool`/`AsTool.wrap`/`AgentAsToolMixin.as_tool`/`AgentToolCall`, applied as core's `max_nesting_depth`. |
| `pirn_agents.specializations.base.gated_agent_response.GatedAgentResponse` | A core `Check` and `Gate(input=value, check=verdict)` (see `EvaluatorOptimizerLoop`'s `CandidateRejectedCheck`); `AcceptCheck` is now a `Check`. |
| `CascadeTier.invoke` and `specializations/routing/_tier_invocation.py::_TierInvocation` | `CascadeTier(llm=LLMProvider)`: each tier runs as an `LLMChatCall` knot; `ModelCascadeRouter`'s `request` is the prompt string. |

`ParallelToolExecutor` keeps its public shape: each call is a tool knot with `KnotConfig(retry=, timeout=, concurrency_group="tools")` under an `Aggregator`, so core's `GovernedDispatch` owns the per-call backoff and timeout. The shadow and bypass ratchets (`tests/core_seams/test_core_seam_shadows.py`, `tests/specializations/base/test_no_engine_bypass.py`) are all `frozenset()` assertions now.

#### `pirn-agents` vocabulary onto core: outcomes, hashing, conventions (PIR-872)

Deleted outright (no shims, no aliases); every caller, test and doc moved in the same change.

| Removed | Replacement |
|---|---|
| `PromptCache.invalidate()`, `.purge_expired()`, `len(cache)` | `await cache.ainvalidate(...)`, `await cache.apurge_expired()`, `await cache.asize()`. |
| `pirn_agents.serialization.canonical_json.CanonicalJson`, `pirn_agents.serialization.opaque_policy.OpaquePolicy` (the whole `pirn_agents.serialization` package) | `pirn.core.content_hasher.ContentHasher.hash(value, strict=True)`; a type that needs a canonical form declares `__pirn_canonical__()`. `ContentDigest.digest` and `TrajectoryCallKey.args_key` now return core's `sha256:`-prefixed hash (cassette/trace keys and trajectory keys change value; neither is persisted across an upgrade). |
| `pirn_agents._internal._require._require` | `pirn_agents._internal.optional_import.OptionalImport.require`. |
| `ApprovalHook` module function `authorize_tool_call()` | `ApprovalHook.authorize()`. |
| `connector_lifespan()` | `ConnectorLifespan.manage()`. |
| `pirn_agents.tools.as_tool.as_tool()` | `AsTool.wrap()` (or `agent.as_tool()`). |
| `pirn_agents.tools.tool_decorator.tool` (`@tool`) | `ToolDecorator.decorate` (`@ToolDecorator.decorate`). |
| `reciprocal_rank_fusion()` | `ReciprocalRankFusion.fuse()`. |
| `decay_score()` | `DecayFunction.score()`. |
| `pirn_agents.testing.tool_test_harness.make_stub_tool`, `assert_tool_schema`, `assert_schema_shape`, `invoke_tool`, `collect_tool_stream` | `StubTool(...)`; `ToolTestHarness.assert_tool_schema`, `.assert_tool_schema_shape`, `.invoke_tool`, `.collect_tool_stream` (static methods). |
| `pirn_agents.tools.bundles.calculator_toolset`/`web_toolset`/`filesystem_toolset`/`data_toolset`/`retrieval_toolset`/`sandbox_toolset` | `Bundles.calculator_toolset()` … `Bundles.sandbox_toolset()`. |
| `pirn_agents.evaluation.eval_gate.EvalGate`, `evaluation.gate_result.GateResult` (not a core `Gate`) | `evaluation.eval_regression_check.EvalRegressionCheck`, `evaluation.eval_regression_verdict.EvalRegressionVerdict`. |
| `SQLAgent(read_only=)` / `SQLExecutor(read_only=)` instance state | The class is the policy: `SQLAgent` is read-only; `specializations.specialized_agents.read_write_sql_agent.ReadWriteSQLAgent` (pattern `read_write_sql_agent`) may write. No upstream knot can flip it (PIR-817). |
| `specializations/multi_agent/_specialist_invoker.py::_SpecialistInvoker` | `specializations.multi_agent.specialist_handle.SpecialistHandle` — `SpecialistInvocation(specialist=SpecialistHandle(agent), ...)`, `ReviewerInvocation(reviewer=SpecialistHandle(agent), ...)`, `await SpecialistHandle(agent).run(**inputs)`. |
| `MapAgent(run_item, ...)` positional form and its default `_config` | `MapAgent(run_item=..., _config=KnotConfig(id=...), ...)`; every setting is a declared knot input and is validated when the batch runs. |
| `DebateRoundFramer(**round_<i>=...)` | `DebateRoundFramer(prior_rounds=...)` — one declared input (an `Aggregator` over the prior rounds, or `()` for round 0). |
| `pirn_agents.batch.batch_item_status.BatchItemStatus`; `BatchItemResult(status=, output=, exception=)`, `.to_result()`, `.from_result()`, `.from_payload()` | `BatchItemResult(outcome=Ok \| Err \| Skipped)`; `succeeded`, `output`, `exception`, `error`, `timed_out` are derived; a resumed item is `Skipped(reason="resumed")`. |
| `BatchProgress.to_run_state()`, `.from_run_state()`, `.with_completed()`, `.with_all()`, `.from_payload()` | None — `BatchProgress` is a per-fire summary only; resume state is `RunHistory` lineage on `item:<batch_id>:<key>`. |
| `pirn_agents.tools.tool_status.ToolStatus`; `ToolResult(result=, error=, status=, exception=)`, `.to_result()` | `ToolResult(call_id=, outcome=Ok \| Err \| Skipped, latency=, tokens=)` (or `ToolResult.from_result(...)`); `result`, `error`, `exception`, `succeeded` and the model-facing `status` string (`"ok"`/`"error"`/`"timeout"`/`"skipped"`) are derived. An error-only view carries an `Err` record, so its text is `"<type>: <message>"`. `ToolResult.with_latency()` is new. |
| `pirn_agents.resilience.failover_outcome.FailoverOutcome` | `FailoverAttempt.result` (`Ok`/`Err`/`Skipped(reason=FailoverAttempt.circuit_open_reason)`); the trace dict carries `outcome` (`"ok"`/`"err"`/`"skipped"`) plus `error_type`. |
| `pirn_agents.resilience.retry_classification.RetryClassification`, `RetrySafetyClassifier.classify()` | `RetrySafetyClassifier.is_safe(error) -> bool` (a retry-safety verdict, not an outcome). |
| `pirn_agents.memory.stores.key_index_unreadable_error.KeyIndexUnreadableError` | None — its only raiser (`MemoryStoreKeyIndex`) was deleted in PIR-864. |
| `ResultCache.get()`/`.put()`/`.has()` (and the subclass overrides) | `cache.get_or_compute(payload, compute)`; raw keyed access is `cache.store` (the core `DataStore`). |
| `pirn_agents.caching.vector_memo_index.VectorMemoIndex` | `EmbeddingCache` stores vectors in a core `InMemoryDataStore`; `EmbeddingCache.invalidate()` is now a coroutine. |

Also changed: `BudgetBreachError`, `StructuredDecodeError`, `SpecialistInvocationError`, `ConstitutionalViolationError`, `McpError`, `PromptRenderError`, `CircuitOpenError`, `LLMProviderError` and `RateLimitSignal` subclass `pirn.exceptions.pirn_error.PirnError` (keeping their builtin base); `TokenBucketRateLimiter` and `AdaptiveConcurrencyController` mix in `PirnOpaqueValue`; the `Retriever`/`Router`/`Writer`/`AgentPipeline` `process()` catch-alls are `**_`. The agents conventions baseline is 0 in every category, and the vocabulary ratchets (`EXCEPTION_ROOTS_WITHOUT_PIRN_ERROR`, `CANONICAL_JSON_IMPORTERS`, `OUTCOME_ENUMS_BESIDE_RESULT`, `PARALLEL_VOCABULARY_IMPORTERS`, `CHECKPOINTS_OUTSIDE_RUN_HISTORY`, `LIFECYCLE_IMPORTERS`) are empty; the keyed-store and structural-type ratchets are now named design inventories with a reason per entry.

#### Core deletions and module-level functions folded into classes (PIR-872)

pirn is alpha: a replaced name is deleted in the same change, never deprecated
(`docs/guides/versioning.md`). Apply this table when upgrading.

| Removed | Use instead |
|---|---|
| `pirn.emitters.base` / `pirn.triggers.base` / `pirn.streaming.base` (module shims) | `pirn.emitters.emitter.Emitter`, `pirn.triggers.trigger.Trigger`, `pirn.streaming.streaming_source.StreamingSource` |
| `pirn.domains.*` import shim (`pirn/domains/`, `DomainCompatFinder`/loader) | `import pirn_<domain>` (`pirn_data`, `pirn_ml`, `pirn_signal`, `pirn_agents`, `pirn_health`, `pirn_oilgas`) |
| `pirn-migrate-imports` console script and `pirn._migrate` | rewrite `pirn.domains.<x>` to `pirn_<x>` directly |
| `Knot._deprecated_since`, `Knot._deprecation_notice` | — (no construction-warning seam; a replaced knot is deleted) |
| `pirn_data.specializations.scd.scd_type_1_overwrite.ScdType1Overwrite` | `pirn_data.specializations.incremental.merge_upsert.MergeUpsert` |
| `pirn.core.hashing.content_hash` (and the `pirn.core.hashing` module) | `pirn.core.content_hasher.ContentHasher.hash` |
| `pirn.yaml_loader.pipeline_loader.load_pipeline` | `PipelineLoader.load_yaml` |
| `pirn.engine.shed.shed.detect_cycle` | `pirn.engine.shed.cycle_detector.CycleDetector.detect` |
| `pirn.check.validator.validate_tapestry` (and the `pirn.check.validator` module) | `pirn.check.tapestry_validator.TapestryValidator.validate` |
| `pirn.managers.redact.redact_common_secrets` (and the `pirn.managers.redact` module) | `pirn.managers.traceback_redactor.TracebackRedactor.redact_common_secrets` |
| `pirn.nodes.continuation.continues` | `pirn.nodes.with_continuation.WithContinuation.attach` |
| `pirn.connectors.connection_config_decorator.connection_config` | `@ConnectionConfigDecorator.apply` |
| `pirn.core.async_callable.is_async_callable` | `AsyncCallable.is_async_callable` |
| `pirn.core.knot_source_record.extract_knot_source` | `KnotSourceRecord.from_knot` |
| `pirn.knot_diff.replay_run` / `compare_runs` | `KnotDiff.replay_run` / `KnotDiff.compare_runs` |
| `pirn.engine.dispatchers.celery_dispatcher.register_celery_worker_task` | `CeleryDispatcher.register_worker_task` |
| `pirn.tapestry.current_emitters` / `current_emitter_error_policy` | `Tapestry.current_emitters()` / `Tapestry.current_emitter_error_policy()` |
| `pirn.viz.tapestry_html_renderer.html_for_tapestry` / `html_for_run` | `TapestryHtmlRenderer.for_tapestry` / `TapestryHtmlRenderer.for_run` |
| `pirn.viz.mermaid_renderer.mermaid_for_tapestry` / `mermaid_for_run` | `MermaidRenderer.for_tapestry` / `MermaidRenderer.for_run` |
| `pirn.viz.tapestry_graph_scanner.scan_folder` | `TapestryGraphScanner.scan` |
| `pirn.viz.explorer_html_generator.generate_explorer_html` | `ExplorerHtmlGenerator.generate` |
| `pirn.tapestry.get_current_store()` | `Tapestry.current_store()` |
| `pirn.tapestry.current_tapestry()` | `Tapestry.current()` |
| `pirn.tapestry.current_run_id()` | `Tapestry.current_run_id()` |
| `pirn.domain_discovery.discover_installed_domains()` | `DomainDiscovery.discover_installed_domains()` |
| `pirn.triggers.trigger.run_forever(trigger, tapestry, ...)` | `trigger.run_forever(tapestry, ...)` |
| `pirn.streaming.streaming_source.run_stream(source, tapestry, ...)` | `source.run_stream(tapestry, ...)` |
| `@pirn.core.knot_factory.knot` / `knot(fn)` | `@KnotFactory.knot` / `KnotFactory.knot(fn)` |

#### Renamed (PIR-872)

| Old | New |
|---|---|
| `pirn.engine.admission.admission_gate.AdmissionGate` | `pirn.engine.admission.admission.Admission` |
| `pirn.engine.admission.limited_admission_gate.LimitedAdmissionGate` | `pirn.engine.admission.limited_admission.LimitedAdmission` |
| `pirn.engine.admission.unbounded_admission_gate.UnboundedAdmissionGate` | `pirn.engine.admission.unbounded_admission.UnboundedAdmission` |
| `pirn.nodes.continuation` (module) | `pirn.nodes.with_continuation` |
| `pirn.core._content_hasher._ContentHasher` | `pirn.core.content_hasher.ContentHasher` |
| `pirn.managers.redact._TracebackRedactor` | `pirn.managers.traceback_redactor.TracebackRedactor` |
| `pirn.check.validator._TapestryValidator` | `pirn.check.tapestry_validator.TapestryValidator` |
| `pirn.domain_discovery._DomainDiscovery` | `pirn.domain_discovery.DomainDiscovery` |
| `InMemoryDataStore.DEFAULT_MAX_VALUES` | `InMemoryDataStore.default_max_values` |
| `InMemoryHistory.DEFAULT_MAX_RUNS` | `InMemoryHistory.default_max_runs` |
| `InvocationIdentity.UNCOMPARABLE_MARKER` | `InvocationIdentity.uncomparable_marker` |
| `pirn_agents.evaluation._callable_identity._CallableIdentity` | `pirn_agents.evaluation.callable_identity.CallableIdentity` |
| `pirn_agents.evaluation._eval_subject._EvalSubject` | `pirn_agents.evaluation.eval_subject.EvalSubject` |
| `pirn_agents.evaluation._eval_case._EvalCase` | `pirn_agents.evaluation.eval_case.EvalCase` |
| `pirn_agents.tools.calculator._safe_evaluator._SafeEvaluator` | `pirn_agents.tools.calculator.safe_evaluator.SafeEvaluator` |
| `pirn_agents.tools.web._text_extractor._TextExtractor` | `pirn_agents.tools.web.text_extractor.TextExtractor` |
| `Tool._call_reported_by_container.set(...)` / `.get()` (read outside `Tool`) | `with Tool.container_reports_call():` / `Tool.call_reported_by_container()` |

The pirn-agents `determinism`, `evaluation` and `tools` subpackages are pyright
strict. `ToolCallCodec.encode_results` and `ToolCallCodec.views` take only
`{call_id: Ok | Err | Skipped}`; the sequence-of-`ToolResult` input is deleted.
`SqliteConnector._clear_credentials` (never called) is deleted. `ToolFactory`
gained `with_parameters(parameters)` (a copy declaring a different `parameters`
schema) and reads a knot class's input contract through core's public
`Knot.reserved_kwargs()`, `Knot.declared_input_schema()` and `Knot.input_annotations()`.
`ToolDecorator.decorate` is overloaded (bare form returns a `FunctionTool`, the
parametrised form a decorator) and takes the function positionally only.
`RunTrace`/`TraceEvent`/`TraceDiff`/`ToolDeclaration.from_payload` are typed
`Mapping[str, Any]` (the runtime `TypeError` guard stays); an `EvalSubject`
metric is typed to return `MetricResult | Awaitable[MetricResult]`.
| `pirn_agents._internal._json_shape._JsonShape` | `pirn_agents._internal.json_shape.JsonShape` |
| `pirn_agents.batch._map_item._MapItem` | `pirn_agents.batch.map_item.MapItem` |
| `pirn_agents.batch._batch_item_streamer._BatchItemStreamer` | `pirn_agents.batch.batch_item_streamer.BatchItemStreamer` |
| `pirn_agents.builder._constant_thunk._ConstantThunk` | `pirn_agents.builder.constant_thunk.ConstantThunk` |
| `pirn_agents.resilience._attempt_candidate._AttemptCandidate` | `pirn_agents.resilience.attempt_candidate.AttemptCandidate` |
| `pirn_agents.resilience._failover_loop._FailoverLoop` | `pirn_agents.resilience.failover_loop.FailoverLoop` |
| `pirn_agents.retrieval._dense_ids._DenseIds` | `pirn_agents.retrieval.dense_ids.DenseIds` |
| `pirn_agents.retrieval._lexical_ids._LexicalIds` | `pirn_agents.retrieval.lexical_ids.LexicalIds` |
| `AgentBuilder._component_label` / `_component_labels` | `AgentBuilder.component_label` / `component_labels` |

`HybridRetrieverBase` is generic in its `process()` return type:
`HybridGraphRetriever` is a `HybridRetrieverBase[list[Mapping[str, Any]]]` and the
`SubTapestry` `HybridRetriever` a `HybridRetrieverBase[Knot]`.
`KeyedLineageStore.put` records its value through a core `Parameter` knot.
The pirn-agents `batch`, `builder`, `context`, `input`, `llm`, `mcp`, `memory`,
`prompt`, `resilience`, `retrieval`, `security`, `sessions` and `types`
subpackages are pyright strict.

`Knot.process` and `SubTapestry.process` declare their catch-all as `**_`, and
the conventions gate no longer applies the knot-subclass rules to pirn-core's
own definition of a framework root (`Knot`, `Aggregator`, …); every subclass is
still checked.

#### Names superseded by the ADR "agents speaks core" (PIR-864)

Every public name below was replaced by an ADR "agents speaks core" workstream and is deleted outright. Each entry names its replacement.

**Tool / agents (WS1):**
- `Tool.invoke()` and the invoke-shaped `Tool` subclass path (`Tool.__init_subclass__`'s legacy detection, `_legacy_tool`/`_legacy_init`/`_legacy_factory`/`_legacy_declaration`) — construct the tool knot and run it in a `Tapestry`, or `ToolFactory.for_call(call)`.
- `ToolFactory.invoke()`, `ToolFactory.as_tool_result()`, `ToolFactory.from_legacy()` — run the call as a knot and read its `Result`; `ToolResult.from_result()` builds the view.
- `BaseTool` — subclass `Tool` directly.
- `ToolSchemaCompiler` — `Tool.declaration()` / `ToolFactory.declaration()` (backed by `Knot.input_json_schema()`).
- `ArgumentValidator` (and the now-empty `pirn_agents.validation` subpackage) — `ToolFactory.validate_arguments()`.
- `AgentSchemaDeriver` — `AgentTool(agent).declaration().parameters`.
- `AgentInvoker` — wrap the agent with `AgentTool` and run the call as a knot.
- `ToolInvocationHook` (and `ParallelToolExecutor`'s `hook=`/`retries=`/`retry_policy=`/`rng=`/`sleep=` constructor kwargs) — observe a call through its `KnotLineage` row and the run's emitters; `retry=KnotRetryPolicy(max_attempts=...)` for retries.
- `_FanoutRunner`, `AsyncFanoutEngine` — one knot per item under a core `Aggregator`; per-item timeout/retry via `KnotConfig.timeout`/`KnotConfig.retry`.
- `AgentTool.invoke()` — `AgentTool.for_call(call)` run as a knot, or `run_view()`.

`ToolResult` was **not** removed: PIR-865 (#348) gave `ToolResult.from_result` a live role rendering gated/approval outcomes to the model (PIR-872 later deleted `ToolStatus` and the `gated=` flag; see above).

**Observability (WS4a):**
- `Tracer`, `OtelSink`, `LoggingSink`, `SpanEmittingToolInvocationHook`, `Span`, `SpanKind`, `SpanStatus`, `OpenSpanEntry`, `ObservabilitySink` — `AgentCallRecorder.record(...)` emits a core `StatusEvent` through the run's own emitters (`OpenTelemetryEmitter`, `LogEmitter`, or any custom `Emitter`); no separate sink or hook to build.

**Sessions / determinism (WS3):**
- `RunCheckpoint`, `RunCheckpointer`, `SessionStore`, `InMemorySessionStore`, `PersistedSessionStore`, `ThreadRepository`, `MemoryStoreKeyIndex` — a session is a chain of engine runs (`SessionChain`); `RunState.from_chain()` projects the read model; `ConversationThread` persists multi-turn history over core's own `DataStore`/`RunHistory`.
- `CassetteStore`, `InMemoryCassetteStore`, `FileCassetteStore` — `CassetteRecorder` records to and replays from `RunHistory`/`DataStore` directly.
- `TrajectoryRecorder` — a `TrajectoryEmitter` attached to a `Tapestry` captures every knot's lineage via `on_lineage` automatically.

**Batch (WS4b):**
- `BatchScheduler`, `BatchCheckpointer` — `MapAgent` resumes from a `RunHistory` lineage query on the item's knot id; pass `history=`/`data_store=`.

`BatchProgress` was **not** removed: `TriggeredBatch`'s `run()` returns it as its per-fire summary (PIR-872 reduced it to a pure summary; see above).

**Concurrency (WS4b/PIR-866):**
- `BackpressureSemaphore`, `Bulkhead`, `ConcurrencyConfig`, `BulkheadConfig` (and their private `_backpressure_admission`/`_admission_slot_knot` implementation) — declare `KnotConfig(concurrency_group=<backend>)` on the knots that call a backend and `ConcurrencyLimits(groups={<backend>: n})` on the run; every knot in that group is metered together by one shared `Admission`. `agent/parallel_tool_executor.py` and three `specializations/` pipelines (`document_processing/ingestion_pipeline.py`, `multi_agent/orchestrator_workers.py`, `rewoo/rewoo_pipeline.py`) that read `ConcurrencyConfig.max_concurrency` as a class-level default now default to a plain literal `8`. `evaluation/run_eval.py::RunEval.run` — the one caller with no `Tapestry` to attach a group to — now bounds its per-item concurrency with a plain `asyncio.Semaphore(concurrency)` (`concurrency` is a plain `int`, default 8) instead.

**Naming (`*Gate` → `*Check`, Knot Design Rule 7):**
- `FactCheckGate`, `InputGuardrailGate`, `OutputGuardrailGate`, `AcceptGate` (pirn-agents), `ChampionChallengerGate` (pirn-ml), `SeismicQCGate` (pirn-oilgas), `ClinicalDataQualityGate`, `GenomicsQCGate` (pirn-health) — construct `FactCheck`, `InputGuardrailCheck`, `OutputGuardrailCheck`, `AcceptCheck`, `ChampionChallengerCheck`, `SeismicQCCheck`, `ClinicalDataQualityCheck`, `GenomicsQCCheck` respectively.

**Miscellaneous:**
- `ResolvedValueKnot` (WS5a) — construct `pirn.core.parameter.Parameter` directly.
- `MessagesPassthrough` (WS5a/WS5b) — `Parameter("seed_messages", tuple[AgentMessage, ...], default=..., ...)` for the constant-seed case (the class's other call shape, an upstream `Knot`, had no in-tree or external caller).
- `ConsensusAggregator` (WS5b) — `ConsensusPipeline`.
- `AgentContext` (WS6b) — `ConversationPayload` (its `extra=` kwarg replaces `AgentContext`'s `metadata`).
- `ContentAddress`, `content_address()` (WS2) — `ContentHasher.hash(value, strict=True)` (`pirn.core.content_hasher`) directly.
- `IdempotencyKeyAssigner.legacy_key()` (WS2 part 2) — `IdempotencyKeyAssigner.assign()` (already the default derivation).
- `AgentSpecLoader`'s legacy flat-dict dialect (WS6a) — `AgentSpecLoader.from_mapping`/`from_json`/`from_yaml`/`from_path` now accept only a core pipeline document (a top-level `nodes:` list); `AgentSpecLoader.to_json`/`to_yaml` now write that same shape (previously the flat dict) so read/write keep round-tripping. `AgentSpec.from_dict()`/`.to_dict()` are unaffected — they still construct/serialise the flat shape directly for a caller that already has one.

**Module-level functions folded into their class (PIR-869 follow-through):**
- `pirn_agents.evaluation.run_eval:run_eval` — `RunEval.run(...)` (already the implementation; the free function was a thin wrapper).
- `pirn_agents.specializations.structured_output.structured_decoder:structured_decode` — `StructuredDecoder.decode_once(...)` (already the implementation).

**Deferred, not removed in this release:** `CanonicalJson` and `OpaquePolicy` are still imported by `determinism/content_digest.py` and `evaluation/trajectory_call_key.py` (both non-durable, in-memory-only per their own module docstrings); retiring those two callers is a decision for whichever lane owns `CanonicalJson`'s eventual retirement, not made unilaterally here. `IdempotencyKeyAssigner.legacy_key()` (the only other caller) is deleted above.

---

### Added (prior)

#### Agentic design patterns guide

`pirn/domains/agents/PATTERNS.md` — a comprehensive reference covering 18 agentic and multi-agentic design patterns with real knot wiring examples: single agent, ReAct loop, planner/router/executor, generator+critic, coordinator/dispatcher, parallel fan-out/gather, synthesiser, hierarchical decomposition, blackboard (MAS shared state), supervision (guardrail stacking), debate framework, four memory patterns, four RAG variants, structured output extraction, specialised agents, agent-as-tool, MCP usage, and swarm (decentralised multi-agent). Every entry maps to the concrete `pirn.domains.agents` knot that implements it.

#### New examples

Seven domain-format examples added to `examples/domain_formats/`:

- **`medical_triage_agent.py`** — Dynamic DAG over a synthetic DICOM study queue; windowing, tissue classification, and anomaly detection knots run concurrently per study; triage decisions route the next study or terminate. Record schema matches `DicomFormat.decode()`.
- **`seismic_survey_pipeline.py`** — SEG-Y trace QC and attribute extraction pipeline; parallel frequency analysis and amplitude QC converge into survey reports. Schema matches `SegyFormat`.
- **`weather_forecast_pipeline.py`** — Synthetic GRIB ensemble pipeline; surface parameter extraction, alert checking, and forecast report assembly. Schema matches `GribFormat`.
- **`ml_evaluation_loop.py`** — Dynamic evaluation loop that registers a benchmark suite (accuracy, latency, memory) per model candidate and promotes or rejects each.
- **`geospatial_layer_analysis.py`** — Site suitability scoring over synthetic GeoJSON/Shapefile layers; four spatial analysis knots run in parallel per site.
- **`hl7v2_message_router.py`** — HL7 v2 message routing pipeline; type-specific handler knots with PHI scrubbing aligned to `Hl7v2Format`.
- **`genomics_batch_qc.py`** — FASTQ sequencing run QC; quality trimming, alignment simulation, and metric assembly. Schema matches `FastqFormat`.

`examples/llm_agent/agent_loop_v2.py` — Rewritten to use real `pirn.domains.agents` composites. The dynamic DAG shell is identical to `agent_loop.py`; action knots now use `ContextBuilder → LLMCall → OutputParser` (`llm_task`), `ReActLoop` (`react`), and `ContextBuilder → Planner → ToolRouter → ToolExecutor` (`planner`). `StubLLMProvider` and `StubTool` satisfy the interfaces without network access.

### Fixed

#### SQLiteHistory bytes and datetime serialization

`SQLiteHistory.record_run()` previously called `model.model_dump_json()` directly, which hard-fails on pydantic models containing `bytes` fields (encoding error) or bare `datetime` objects (not JSON-serialisable). Replaced with `_model_to_json(model)` — a thin wrapper over `json.dumps(model.model_dump(mode="python"), default=_json_default)` where `_json_default` encodes `bytes` as `{"__bytes_b64__": "<base64>"}`, `datetime`/`date` objects via `.isoformat()`, and dataclasses via `dataclasses.asdict()`. All example pipelines including those with binary-payload formats (DICOM, SEG-Y, GRIB) now persist run history correctly without per-pipeline workarounds.

#### Domain libraries (Phase 4)

Six domain-specific knot libraries are now available under `pirn/domains/`, each isolated behind its own optional extra:

- **`pirn[data]`** — tiered data-frame knots (Tier 1 dict batches, Tier 2 pandas/Polars/DuckDB/DataFusion, Tier 2.5 Modin, Tier 3 Ibis/Spark/Dask/Ray, Tier 4 Lance/Eland), plus tabular transform knots, validation integrations (Pandera, Great Expectations), and quality gates.
- **`pirn[agents]`** — LLM-backed knots, tool use, memory stores, planning, control gates, RAG, ReAct, multi-agent coordination, structured output extraction, and document processing pipelines.
- **`pirn[ml]`** — data prep, feature engineering, training, evaluation, deployment, shadow deployers, drift monitors, lineage tracking, and pre-built task pipelines (classification, regression, forecasting, NLP, computer vision).
- **`pirn[health]`** — DICOM, FHIR R4/R5, HL7v2, EDF/BDF, CDA, NIfTI/NIfTI2, FASTA, FASTQ, VCF, BCF connectors with PHI redaction and genomics processing knots.
- **`pirn[signal]`** — time-series transforms, DSP knots (FFT, filtering, windowing), audio format connectors (WAV, FLAC, MP3/Ogg, AIFF), and wavelet processing via PyWavelets.
- **`pirn[oilgas]`** — SEG-Y seismic, LAS well-log, and WITSML connectors; trace/header extraction and depth-log transform knots.

#### File format connectors — approximately 98 formats across 16 categories

**Wave 1 — Universal tabular formats (pirn/domains/connectors/file_formats/)**
- CSV, JSON, NDJSON, TSV, XML — streaming line-by-line row encoders/decoders
- Parquet, ORC, Avro, Feather — columnar binary formats via PyArrow/fastavro

**Wave 2 — Compression codecs (pirn/domains/connectors/file_formats/codecs/)**
- `GzipFormat`, `Bzip2Format` — stdlib; no extra required
- `ZstdFormat` (`pirn[zstd]`), `SnappyFormat` (`pirn[snappy]`), `Lz4Format` (`pirn[lz4]`)
- `CompressedFileFormat` — wraps any `StreamingFileFormat` with any codec

**Wave 2 — Archive formats**
- `TarFormat`, `ZipFormat` — streaming member extraction with zip-slip path-traversal protection

**Wave 2 — Lakehouse table formats**
- `DeltaFormat` (`pirn[delta]`) — Delta Lake read/write via `deltalake`
- `IcebergFormat` (`pirn[iceberg]`) — Apache Iceberg read via `pyiceberg`
- `HudiFormat` (`pirn[hudi]`) — Apache Hudi read via PyArrow (write path requires Spark/Java writer; Python write is not yet stable)

**Wave 3 — Office and document formats**
- `XlsxFormat` (`pirn[xlsx]`), `OdsFormat` (`pirn[ods]`) — spreadsheets
- `DocxFormat` (`pirn[docx]`), `PptxFormat` (`pirn[pptx]`) — Word/PowerPoint
- `PdfFormat` (`pirn[pdf]`) — read via pypdf, write via reportlab
- `RtfFormat` (`pirn[rtf]`), `EpubFormat` (`pirn[epub]`) — rich text / e-books
- `HtmlFormat` (`pirn[html]`), `MarkdownFormat` (`pirn[markdown]`) — markup

**Wave 3 — Scientific / multidimensional formats**
- `Hdf5Format` (`pirn[hdf5]`) — HDF5 dataset/group/attribute access via h5py
- `NetcdfFormat` (`pirn[netcdf]`) — NetCDF-4 via netCDF4
- `ZarrFormat` (`pirn[zarr]`) — chunked array stores
- `MatlabFormat` (`pirn[matlab]`) — MATLAB `.mat` files via SciPy

**Wave 3 — Image formats**
- `ImageFormat` (`pirn[image]`) — PNG, JPEG, WebP via Pillow
- `TiffFormat` (`pirn[tiff]`) — multi-page TIFF via tifffile + Pillow
- `HeicFormat` (`pirn[heic]`) — HEIC/HEIF via pillow-heif

**Wave 3 — Geospatial formats**
- `GeoJsonFormat` (`pirn[geojson]`), `ShapefileFormat` (`pirn[shapefile]`)
- `KmlFormat` (`pirn[kml]`), `GeoTiffFormat` (`pirn[geotiff]`), `GeoPackageFormat` (`pirn[geopackage]`)

**Wave 3 — ML artifact formats**
- `OnnxFormat` (`pirn[onnx]`) — whole-model protobuf with optional `onnx.checker` validation
- `SafetensorsFormat` (`pirn[safetensors]`) — RCE-safe Hugging Face tensor storage
- `JoblibFormat` (`pirn[joblib]`) — joblib/pickle with mandatory signer or explicit `allow_unsigned` acknowledgement
- `PytorchFormat` (`pirn[pytorch]`) — PyTorch state dicts; defaults `weights_only=True`; full-model loading requires signer
- `TfSavedModelFormat` (`pirn[tensorflow]`) — SavedModel directory bundled as ZIP
- `GgufFormat` (`pirn[gguf]`) — llama.cpp quantised LLM weights
- `TfliteFormat` (`pirn[tflite]`) — TFLite FlatBuffer models

**Wave 4 — Healthcare formats (pirn/domains/connectors/file_formats/healthcare/)**
- `DicomFormat` (`pirn[health]`) — DICOM image/RT/SR with built-in PHI redaction
- `FhirFormat` (`pirn[health]`) — FHIR R4/R5 JSON bundles via fhir.resources
- `Hl7v2Format` (`pirn[health]`) — HL7v2 ADT/ORM/ORU pipe-encoded messages with PHI tag stripping
- `EdfFormat` (`pirn[health]`) — EDF/BDF physiological signal files via pyedflib; PHI-bearing header fields scrubbed on request
- `CdaFormat` (`pirn[health]`) — CDA R2 XML clinical documents with configurable PHI tag redaction
- `NiftiFormat` (`pirn[health]`) — NIfTI-1 and NIfTI-2 neuroimaging via nibabel; BIDS companion sidecar support; zip-slip-safe BIDS archive extraction

**Wave 4 — Genomics formats**
- `FastaFormat` (`pirn[genomics]`) — FASTA sequence files via pyfaidx
- `FastqFormat` (`pirn[genomics]`) — FASTQ read files with quality score parsing
- `VcfFormat` (`pirn[genomics]`) — VCF variant call files via pysam
- `BcfFormat` (`pirn[genomics]`) — BCF binary variant files via pysam

#### Convenience aggregate extras

- `pirn[all-frames]` — all Tier-2 single-machine CPU frame engines (polars, pandas, pyarrow, duckdb, datafusion)
- `pirn[all-lazy]` — all Tier-3 push-down/lazy engines (ibis, pyspark, ray[data], dask)
- `pirn[all-domains]` — all domain library dependencies
- `pirn[all-db]`, `pirn[all-storage]`, `pirn[all-stream]`, `pirn[all-saas]`, `pirn[all-observability]` — groupings for connector categories

#### Documentation

- `docs/domains/agents.md` — agents domain reference: interfaces, sub-packages, code examples
- `docs/domains/ml.md` — ML domain reference: artifact formats with security properties, providers, sub-packages, code examples
- Domain libraries section added to README
- CHANGELOG introduced (this file)

### Security

- **PHI redaction** — DICOM, FHIR, HL7v2, EDF/BDF, and CDA format connectors include configurable PHI-field scrubbing. Redaction events are content-addressed through pirn's lineage layer so every scrub is auditable.
- **ML deserialization guards** — `JoblibFormat` and `PytorchFormat` constructors refuse unsigned construction. Production use requires a `Signer` (HMAC-SHA256 signs before emission; verifies before load). Dev/test must explicitly pass `allow_unsigned=True`.
- **Zip-slip protection** — `ZipFormat`, `TarFormat`, `TfSavedModelFormat`, and `NiftiFormat` (BIDS archive extraction) guard against absolute and parent-directory member paths.
- **`weights_only=True` default** — `PytorchFormat` defaults to PyTorch's safe-mode loader, which restores tensor data only and refuses arbitrary callables.

### Fixed

- Removed module-level constants from domain connector files; moved to class-level or instance attributes per SOLID conventions.
- Removed nested function definitions from connector encode/decode paths.
- Replaced `Protocol` usage with explicit interface base classes (`LLMProvider`, `Tool`, `MemoryStore`, `EmbeddingProvider`, `FeatureStoreProvider`, `ImageEncoderProvider`, `LineageStore`) in line with pirn's one-class-per-file, interface-not-Protocol convention.
- Enforced one class per file throughout `pirn/domains/`.
- Corrected import ordering (stdlib → third-party → pirn-internal) in newly added modules.
- Suppressed `pyright` `reportMissingImports` for optional heavy extras (onnx, torch, tensorflow, etc.) that are imported lazily.

---

[Unreleased]: https://github.com/snoodleboot-io/pirn/compare/v0.3.0...HEAD
