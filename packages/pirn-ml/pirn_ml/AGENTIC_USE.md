# AGENTIC_USE — pirn_ml

> This domain provides typed, async knots for the full ML lifecycle (data prep through deployment and lineage) — it does NOT include data-storage backends, streaming infrastructure, or the training framework libraries themselves (those are user-supplied).

---

## Mental model

The ML pipeline maps directly onto pirn's knot graph:

```
DatasetLoader → TrainTestSplit → [Scaler / Encoder / Imputer / EmbeddingExtractor]
    → Trainer / HyperparamSearch / EnsembleBuilder
    → Evaluator → MetricCheck
    → ModelSerializer → ModelRegistrar
    → Predictor / ShadowDeployer
```

Each stage is a `Knot`. Wire them in a `Tapestry` context; pirn handles execution order, content-addressed lineage, and result routing. Swap any knot without touching adjacent knots.

**Artifact formats** are separate connector classes (`pirn/connectors/file_formats/`) and plug into `ModelSerializer` (or are used standalone). Each format class receives or emits raw bytes and surfaces metadata alongside the artifact. Two formats — `JoblibFormat` and `PytorchFormat` — wrap pickle-based serialisation; both enforce an HMAC-SHA256 signing contract by default. `SafetensorsFormat`, `OnnxFormat`, `GgufFormat`, and `TfliteFormat` have no pickle path and need no signer.

**Provider interfaces** (`MLEmbeddingProvider`, `FeatureStoreProvider`, `ImageEncoderProvider`, `LineageStore`) define the external-system contracts. You supply the implementation; pirn defines what it calls.

---

## Implementation status

Knots in this package either compute their real result or raise `NotImplementedError`; none returns a fabricated score, prediction, id or row count. Wiring (constructors, input validation, Tapestry graphs) works for all of them; the unimplemented ones fail when they run.

**Base classes you subclass.** `Evaluator` (override `_score`), `Trainer` (override `process`), `HyperparamSearch` (override `_score_candidate`; the `bayesian` strategy is unimplemented and raises). There is no bundled concrete trainer or evaluator.

**Not implemented yet (raise `NotImplementedError` after validating inputs).**
`Explainer`, `FairnessAudit`, `EnsembleBuilder`, `Predictor`, `Encoder`, `Imputer`, `Scaler`, `PolynomialFeatures`, `EmbeddingExtractor`, `ImageEmbeddingExtractor`; `ModelSerializer` for every format except `json`; `Sampler` with `stratify_column`.
In `specializations`: every `evaluation` analyzer (adversarial robustness, backtesting, calibration, confusion matrix, fairness auditor, NLG, prediction interval, ranking, residual, ROC/AUC, threshold optimizer), the drift and explanation knots (`ConceptDriftDetector`, `DataDriftDetector`, `DriftMonitor`, `PredictionDriftMonitor`, `SHAPExplainer`, `LIMEExplainer`), `CanaryDeployer`, `BatchInferencePipeline`, the A/B significance step of `ABTestPipeline`, `HyperbandTuner`, and the ten manifest-only feature-engineering knots (`FeatureStoreReaderKnot`, `FourierFeatureGenerator`, `FrequencyEncoder`, `HashEncoder`, `InteractionFeatureGenerator`, `LagAppendKnot`, `NGramExtractor`, `RollingStatisticsGenerator`, `TFIDFExtractor`).
Pipelines and task pipelines composed from these (training, evaluation, experiments, task pipelines) raise when the unimplemented step runs.

**Real at the manifest level.** `TrainTestSplit` and `Sampler` partition row positions with a seeded shuffle and record them in `DatasetManifest.row_indices` (a packed `RowSelection`; the audit view and content hash carry only its count and sha256, never the positions); `FeatureStore` writes one partition-metadata row per partition (not feature values); `ShadowDeployer` and `ModelLineageTracker` record events in the `LineageStore` and do not serve traffic.

---

## Install

```bash
# Core ML domain (numpy, pandas, scikit-learn, joblib).
pip install "pirn-ml[ml]"

# Artifact format extras (the format classes live in pirn-core) — add what you need:
pip install "pirn-core[onnx]"          # OnnxFormat — ONNX validation
pip install "pirn-core[safetensors]"   # SafetensorsFormat — Hugging Face safetensors
pip install "pirn-core[joblib]"        # JoblibFormat — scikit-learn / joblib persistence
pip install "pirn-core[pytorch]"       # PytorchFormat — PyTorch state dicts
pip install "pirn-core[tensorflow]"    # TfSavedModelFormat — TF SavedModel
pip install "pirn-core[gguf]"          # GgufFormat — llama.cpp quantised weights
pip install "pirn-core[tflite]"        # TfliteFormat — TFLite runtime (lighter than full TF)
```

---

## Source map

```
pirn_ml/
├── __init__.py                     # empty public surface; lazy-import pattern
├── types/                          # shared value types
│   ├── dataset_manifest.py         # DatasetManifest — name, feature/target names, row count, source URI
│   ├── ml_features.py              # MLFeatures — feature matrix + optional target vector (numpy)
│   ├── dataset_payload.py          # DatasetPayload — Payload[DatasetManifest, MLFeatures]
│   ├── split_manifest.py           # SplitManifest — train / test / optional validation DatasetManifests
│   ├── split_arrays.py             # SplitArrays — train/test arrays
│   ├── data_split_payload.py       # DataSplitPayload — Payload[SplitManifest, SplitArrays]
│   ├── model_manifest.py           # ModelManifest — model id, algorithm, hyperparameters, features
│   ├── fitted_estimator.py         # FittedEstimator — fitted estimator object + algorithm
│   ├── trained_model_payload.py    # TrainedModelPayload — Payload[ModelManifest, FittedEstimator]
│   ├── eval_metadata.py            # EvalMetadata — model id, dataset name, evaluated_at
│   ├── eval_metrics.py             # EvalMetrics — metric scores + details
│   └── eval_report_payload.py      # EvalReportPayload — Payload[EvalMetadata, EvalMetrics]
├── ml_embedding_provider.py        # MLEmbeddingProvider: embed(texts, *, model) -> list[list[float]]
├── feature_store_provider.py       # FeatureStoreProvider: get_features / write_features
├── image_encoder_provider.py       # ImageEncoderProvider: encode(images, *, model) -> list[list[float]]
├── lineage_store.py                # LineageStore: log_event / fetch_lineage
├── data_prep/
│   ├── dataset_loader.py           # DatasetLoader — file / lakehouse / SQL source → DatasetPayload
│   ├── dataset_assembler.py        # DatasetAssembler — DataBatch → DatasetPayload
│   ├── train_test_split.py         # TrainTestSplit — train / test / optional validation SplitManifest
│   ├── sampler.py                  # Sampler — n / fraction sample, optional stratify column
│   └── cross_validator.py          # CrossValidator — k-fold SplitManifests
├── features/
│   ├── scaler.py                   # Scaler — standardise / minmax / robust
│   ├── encoder.py                  # Encoder — onehot / ordinal / target
│   ├── imputer.py                  # Imputer — mean / median / constant
│   ├── polynomial_features.py      # PolynomialFeatures — polynomial and interaction features
│   ├── feature_selector.py         # FeatureSelector — mutual_information / variance / rfe
│   ├── embedding_extractor.py      # EmbeddingExtractor — text column → vectors via MLEmbeddingProvider
│   ├── image_embedding_extractor.py# ImageEmbeddingExtractor — image column → vectors via ImageEncoderProvider
│   └── feature_store.py            # FeatureStore — write split features to a FeatureStoreProvider
├── training/
│   ├── trainer.py                  # Trainer — algorithm + hyperparameters → ModelManifest
│   ├── hyperparam_search.py        # HyperparamSearch — grid / random / bayesian → best ModelManifest
│   └── ensemble_builder.py         # EnsembleBuilder — stacking / blending / voting over ModelManifests
├── evaluation/
│   ├── evaluator.py                # Evaluator — score a ModelManifest on the test split → EvalReportPayload
│   ├── metric_check.py             # MetricCheck — True iff metric >= min_value
│   ├── explainer.py                # Explainer — permutation / shap / linear importances
│   └── fairness_audit.py           # FairnessAudit — parity scores per sensitive column
├── deployment/
│   ├── model_serializer.py         # ModelSerializer — ModelManifest metadata → JSON bytes
│   ├── model_registrar.py          # ModelRegistrar — bytes → ObjectStore + LineageStore event
│   ├── predictor.py                # Predictor — batch inference for a model id
│   └── shadow_deployer.py          # ShadowDeployer — log a shadow_deployment event, return its id
├── assemblers/
│   ├── __init__.py
│   └── trained_model_object_store_assembler.py — bytes + ModelManifest → TrainedModelPayload
├── disassemblers/
│   ├── __init__.py
│   ├── trained_model_object_store_disassembler.py — TrainedModelPayload → bytes
│   ├── dataset_object_store_disassembler.py       — DatasetPayload → bytes
│   ├── data_split_object_store_disassembler.py    — DataSplitPayload → bytes
│   └── eval_report_database_disassembler.py       — EvalReportPayload → list[tuple]
└── specializations/                # Pre-built SubTapestry pipelines
    ├── task_pipelines/             # BinaryClassificationPipeline, MulticlassClassificationPipeline,
    │                               # RegressionPipeline, ForecastingPipeline, NLPPipeline, ComputerVisionPipeline,
    │                               # TimeSeriesForecastingPipeline, AnomalyDetectionPipeline,
    │                               # CollaborativeFilteringPipeline, TextClassificationPipeline,
    │                               # NamedEntityRecognitionPipeline, ImageClassificationPipeline,
    │                               # ClusteringPipeline, DimensionalityReductionPipeline, ActiveLearningLoop,
    │                               # SupervisedTaskPipeline (shared base)
    ├── training/                   # SklearnTrainerPipeline, XGBoostTrainerPipeline, NeuralNetTrainerPipeline,
    │                               # EarlyStoppingTrainer, LRSchedulerTrainer,
    │                               # BaggingEnsembleBuilder, StackingEnsembleBuilder, BlendingEnsembleBuilder,
    │                               # FineTuningTrainer, OnlineLearnerTrainer, SemiSupervisedTrainer,
    │                               # SelfSupervisedPretrainer
    ├── evaluation/                 # ClassificationEvalPipeline, RegressionEvalPipeline, RankingEvalPipeline,
    │                               # TimeSeriesEvalPipeline, EvalPipelineBase, WalkForwardValidator,
    │                               # ThresholdOptimizer, CalibrationFitter, ROCAUCAnalyzer,
    │                               # ConfusionMatrixAnalyzer, ResidualAnalyzer, PredictionIntervalEstimator,
    │                               # BacktestingEvaluator, RankingEvaluator, NLGEvaluator, BiasDetector,
    │                               # FairnessAuditor, AdversarialRobustnessEvaluator
    ├── experiments/                # GridSearchTuner, BayesianSearchTuner, RandomSearchTuner, HyperbandTuner,
    │                               # StratifiedKFoldValidator, KFoldCrossValidator, TimeSeriesCrossValidator,
    │                               # GroupKFoldCrossValidator, TimeSeriesSplitterValidator, KFoldValidatorBase,
    │                               # AblationStudyPipeline, BaselineEstablisher, ChampionChallengerCheck
    ├── feature_engineering/        # FeatureStoreReader, FeatureStoreReaderKnot, FeatureStoreWriter,
    │                               # TextEmbeddingExtractor, FeatureEngineeringImageEmbeddingExtractor,
    │                               # LagFeatureGenerator, LagAppendKnot,
    │                               # TargetEncoder, FrequencyEncoder, HashEncoder,
    │                               # RollingStatisticsGenerator, FourierFeatureGenerator,
    │                               # InteractionFeatureGenerator, TFIDFExtractor, NGramExtractor
    └── production/                 # FullTrainDeployPipeline, ShadowDeploymentPipeline, ABTestPipeline,
                                    # ContinuousTrainingPipeline, DriftMonitor, ModelLineageTracker,
                                    # CanaryDeployer,
                                    # DataDriftDetector, ConceptDriftDetector, PredictionDriftMonitor,
                                    # PerformanceTriggeredRetrainer, BatchInferencePipeline,
                                    # SHAPExplainer, LIMEExplainer
```

---

## Assembler and Disassembler knots

ML artifacts cross the domain boundary through assembler and disassembler knots.

### Assembler

| Knot | Input | Output |
|------|-------|--------|
| `TrainedModelObjectStoreAssembler` | `bytes` + `ModelManifest` | `TrainedModelPayload` |

Receives raw bytes from an `ObjectStoreReadSource` and deserialises via joblib. Does not perform I/O.

### Disassemblers

| Knot | Input | Output | Destination |
|------|-------|--------|-------------|
| `TrainedModelObjectStoreDisassembler` | `TrainedModelPayload` | `bytes` | object store |
| `DatasetObjectStoreDisassembler` | `DatasetPayload` | `bytes` | object store |
| `DataSplitObjectStoreDisassembler` | `DataSplitPayload` | `bytes` | object store |
| `EvalReportDatabaseDisassembler` | `EvalReportPayload` | `list[tuple]` | database |

### Note on ModelRegistrar and Predictor

`ModelRegistrar` and `Predictor` are **not** assembler/disassembler knots — they are domain knots that own their I/O by design:

- `ModelRegistrar` — Sink that receives already-serialised bytes from `ModelSerializer` and writes them to an `ObjectStore`, logging lineage. The I/O is intentional and atomic.
- `Predictor` — Domain knot that loads a model and scores features. Owns its load path by design.

Do not replace these with disassemblers.

---

## Artifact formats and security

All format classes live in `pirn/connectors/file_formats/`.

| Format | Class | Extra | Signer required | Notes |
|--------|-------|-------|-----------------|-------|
| ONNX | `OnnxFormat` | `pirn-core[onnx]` | No | Protobuf parser; no pickle path. `validate=True` (default) calls `onnx.checker.check_model`. Treat untrusted payloads as potentially triggering upstream library bugs. |
| SafeTensors | `SafetensorsFormat` | `pirn-core[safetensors]` | No | RCE-safe by design — no embedded code during deserialisation. `include_data=False` emits shape/dtype only, useful for large models. |
| Joblib | `JoblibFormat` | `pirn-core[joblib]` | Yes (or `allow_unsigned=True`) | Wraps pickle internally. HMAC-SHA256 signs before emit, verifies before load. `allow_unsigned=True` is dev/test only. |
| PyTorch | `PytorchFormat` | `pirn-core[pytorch]` | Yes (or `allow_unsigned=True`) | `torch.load` with `weights_only=False` is an RCE sink. Defaults to `weights_only=True`. Full model loading needs signer or `allow_unsigned=True`. |
| TF SavedModel | `TfSavedModelFormat` | `pirn-core[tensorflow]` | No | Zips the SavedModel directory on encode; extracts to temp dir on decode with path-traversal guards. Malicious models may embed arbitrary ops. |
| GGUF | `GgufFormat` | `pirn-core[gguf]` | No | llama.cpp quantised weights. No pickle path. Malformed payloads may trigger upstream parser bugs. |
| TFLite | `TfliteFormat` | `pirn-core[tflite]` | No | FlatBuffer format; falls back to `tensorflow.lite.Interpreter` when `tflite-runtime` is absent. Custom ops in malicious models are a risk. |

Every format implements the `FileFormat` streaming contract: `read(body)` takes an async iterator of byte chunks (what `ObjectStore.get(key)` returns) and yields records; `write(records)` takes an async iterator of records and yields byte chunks.

```python
from pirn.backends.signer import Signer
from pirn.connectors.file_formats.joblib_format import JoblibFormat
from pirn.connectors.file_formats.safetensors_format import SafetensorsFormat

# SafeTensors — no signer required.
fmt = SafetensorsFormat(include_data=True)
records = [record async for record in fmt.read(await store.get("model.safetensors"))]

# Joblib — production: always use a signer.
signer = Signer.from_env()  # base64 key from PIRN_SIGNING_KEY, or Signer(key=b"...")
fmt = JoblibFormat(signer=signer)

# Joblib — dev/test only.
fmt = JoblibFormat(allow_unsigned=True)
```

---

## Canonical pattern

Training pipeline: data prep → feature engineering → train → gate → serialise → register.

```python
import asyncio
from pathlib import Path

from pirn.connectors.file_formats.csv_format import CsvFormat
from pirn.connectors.object_storage.local_filesystem_config import LocalFilesystemConfig
from pirn.connectors.object_storage.local_filesystem_store import LocalFilesystemStore
from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry
from pirn_ml.data_prep.dataset_loader import DatasetLoader
from pirn_ml.data_prep.train_test_split import TrainTestSplit
from pirn_ml.deployment.model_registrar import ModelRegistrar
from pirn_ml.deployment.model_serializer import ModelSerializer
from pirn_ml.evaluation.evaluator import Evaluator
from pirn_ml.evaluation.metric_check import MetricCheck
from pirn_ml.features.scaler import Scaler
from pirn_ml.training.trainer import Trainer


async def main() -> None:
    store = LocalFilesystemStore(LocalFilesystemConfig(root=Path("data")))
    features = ["amount", "age", "tenure"]

    with Tapestry() as t:
        dataset = DatasetLoader(
            name="fraud",
            feature_names=features,
            target_name="is_fraud",
            store=store,
            file_format=CsvFormat(),
            key=Parameter("dataset_key", str),
            _config=KnotConfig(id="load"),
        )
        split = TrainTestSplit(dataset=dataset, test_fraction=0.2, _config=KnotConfig(id="split"))
        scaled = Scaler(split=split, columns=features, method="standardise", _config=KnotConfig(id="scale"))
        model = Trainer(
            split=scaled,
            algorithm="logistic_regression",
            hyperparameters={"max_iter": 500},
            _config=KnotConfig(id="train"),
        )
        report = Evaluator(model=model, split=scaled, metrics=["f1"], _config=KnotConfig(id="eval"))
        MetricCheck(report=report, metric="f1", min_value=0.80, raise_on_fail=True, _config=KnotConfig(id="gate"))
        # ModelSerializer serialises ModelManifest metadata only (see anti-patterns).
        serialized = ModelSerializer(model=model, format="json", _config=KnotConfig(id="serialize"))
        ModelRegistrar(
            serialized=serialized,
            model=model,
            lineage=my_lineage_store,  # your LineageStore implementation
            store=store,
            _config=KnotConfig(id="register"),
        )

    result = await t.run(RunRequest(parameters={"dataset_key": "train.csv"}))
    print(result.outputs["eval"])      # EvalReportPayload
    print(result.outputs["gate"])      # True if f1 >= 0.80
    print(result.outputs["register"])  # model_id


asyncio.run(main())
```

For pre-built pipelines, prefer the specialisations:

```python
from pirn_ml.specializations.task_pipelines.binary_classification_pipeline import (
    BinaryClassificationPipeline,
)

pipeline = BinaryClassificationPipeline(
    pool=pool,  # a DatabaseConnectionPool
    query="SELECT * FROM transactions",
    target_column="is_fraud",
    feature_names=["amount", "age", "tenure"],
    algorithm="logistic",
    _config=KnotConfig(id="classify"),
)
```

For dynamic registry sweeps (e.g. evaluating N models in sequence without knowing N upfront), use `Tapestry.current_store()` inside `process()` to register successor knots at runtime and pass `extensible=True` to `t.run()`. See `examples/domain_formats/ml_evaluation_loop/`.

---

## Anti-patterns

### Loading Joblib or PyTorch artifacts without a signer in production

`JoblibFormat(allow_unsigned=True)` and `PytorchFormat(allow_unsigned=True)` skip HMAC verification. Any tampered or malicious payload will be deserialised without warning. Reserve both flags for unit tests and local development only; production code must pass a `Signer` instance.

### Using `ModelSerializer` expecting actual fitted-model bytes

`ModelSerializer` implements only `format="json"`, which serialises the `ModelManifest` metadata fields (model id, algorithm, hyperparameters, feature names) — not the fitted estimator object. Every artifact format (`joblib`, `pickle`, `onnx`, `xgboost-json`, `pytorch`) raises `NotImplementedError`. Subclass `ModelSerializer` and override `process()`, or use a format connector directly (`JoblibFormat`, `OnnxFormat`, etc.) alongside your own persistence logic.

To persist the fitted estimator itself, use a format connector (`JoblibFormat`, `SafetensorsFormat`, etc.) to serialise to bytes first, then pass the bytes to `ModelSerializer` or directly to `ModelRegistrar`.

### Using `TfSavedModelFormat` expecting a plain file path

`TfSavedModelFormat` ZIP-wraps the entire SavedModel directory on encode and extracts to a temporary directory on decode. Do not pass a file path directly to the format class; pass the raw bytes of the ZIP archive. The temp dir is cleaned up after decoding.

### Wiring `MetricCheck` with a `thresholds` dict

`MetricCheck` takes a single `metric: str` and `min_value: float`, not a dict of thresholds. To gate on multiple metrics, chain multiple `MetricCheck` knots in series.

### Ignoring `MLEmbeddingProvider.close()` in long-running processes

`MLEmbeddingProvider`, `FeatureStoreProvider`, `ImageEncoderProvider`, and `LineageStore` all expose `close()`. Call it (or use an async context manager if the implementation provides one) to release connections and null credential references. Skipping `close()` leaks connections and leaves API keys in memory.

### Passing a `CrossValidator` output directly to `Trainer`

`CrossValidator` produces a tuple of `k` `SplitManifest` folds; `Trainer` expects a single `SplitManifest`. Use the `KFoldCrossValidator` or `StratifiedKFoldValidator` specialisation, which handles the fold loop internally.

---

## Constraints and gotchas

- **Lazy extras guard.** The core interfaces and types import without optional deps. Knots that need an optional SDK import it inside the method through `OptionalDependency.require(module, extra=..., package="pirn-ml")` — the missing-extra `ImportError` fires when that knot runs, not at install or import time, and names the `pip install "pirn-ml[<extra>]"` command.
- **`MetricCheck` raises `KeyError` on unknown metric names.** The knot does not silently skip absent metrics — it raises. Ensure the metric key is one of the `metrics` you passed to `Evaluator` (they land in `EvalReportPayload.data.scores`).
- **`ShadowDeployer` does not serve traffic.** It logs a `shadow_deployment` event to the `LineageStore` and returns the deployment id; routing requests to the shadow model is up to you.
- **`ModelRegistrar` depends on a `LineageStore` and an `ObjectStore`.** There is no default built-in lineage store. Wire in an MLflow, Weights & Biases, or custom `LineageStore` implementation before running; the bytes are written under `models/<model_id>.bin`.
- **Dynamic DAG expansion requires `extensible=True`.** When knots register successor knots at runtime via `Tapestry.current_store()`, call `await t.run(extensible=True)`. Without the flag, pirn treats the initial graph as final and will not resolve the dynamically registered knots.
- **`TrainTestSplit` fractions must sum below 1.** `test_fraction + validation_fraction >= 1` raises at runtime — not at graph construction time.

---

## Quick reference

| Task | Knot / Format / Class |
|------|-----------------------|
| Load dataset | `DatasetLoader` |
| Train/test split | `TrainTestSplit` |
| k-fold cross-validation | `CrossValidator` |
| Scale features | `Scaler` |
| Encode categoricals | `Encoder` |
| Impute missing values | `Imputer` |
| Text embeddings | `EmbeddingExtractor` + `MLEmbeddingProvider` |
| Image embeddings | `ImageEmbeddingExtractor` + `ImageEncoderProvider` |
| Feature store I/O | `FeatureStore` + `FeatureStoreProvider` |
| Fit a model | `Trainer` |
| Hyperparameter search | `HyperparamSearch` |
| Ensemble | `EnsembleBuilder` |
| Evaluate model | `Evaluator` |
| Gate on a metric | `MetricCheck` |
| Explain predictions | `Explainer` |
| Fairness audit | `FairnessAudit` |
| Serialise artifact (metadata) | `ModelSerializer` |
| Serialise sklearn/joblib artifact | `JoblibFormat` + `Signer` |
| Serialise PyTorch artifact | `PytorchFormat` + `Signer` |
| Serialise ONNX artifact | `OnnxFormat` |
| Serialise SafeTensors artifact | `SafetensorsFormat` |
| Register model with lineage | `ModelRegistrar` + `LineageStore` |
| Batch inference | `Predictor` |
| Champion/challenger routing | `ShadowDeployer` |
| Full train-to-deploy pipeline | `specializations/production/FullTrainDeployPipeline` |
| A/B test pipeline | `specializations/production/ABTestPipeline` |
| Drift monitoring | `specializations/production/DriftMonitor` |
| Dynamic multi-model evaluation | `Tapestry.current_store()` + `extensible=True` (see `examples/domain_formats/ml_evaluation_loop/`) |
| k-fold (plain) | `specializations/experiments/KFoldCrossValidator` |
| k-fold (time series) | `specializations/experiments/TimeSeriesCrossValidator` |
| k-fold (grouped) | `specializations/experiments/GroupKFoldCrossValidator` |
| Random hyperparameter search | `specializations/experiments/RandomSearchTuner` |
| Hyperband early-stopping search | `specializations/experiments/HyperbandTuner` |
| Frequency / hash encoding | `specializations/feature_engineering/FrequencyEncoder`, `HashEncoder` |
| Rolling window statistics | `specializations/feature_engineering/RollingStatisticsGenerator` |
| Fourier / interaction features | `specializations/feature_engineering/FourierFeatureGenerator`, `InteractionFeatureGenerator` |
| TF-IDF / n-gram extraction | `specializations/feature_engineering/TFIDFExtractor`, `NGramExtractor` |
| Early stopping | `specializations/training/EarlyStoppingTrainer` |
| LR scheduler training | `specializations/training/LRSchedulerTrainer` |
| Bagging / stacking / blending ensembles | `specializations/training/BaggingEnsembleBuilder`, `StackingEnsembleBuilder`, `BlendingEnsembleBuilder` |
| Fine-tuning pretrained model | `specializations/training/FineTuningTrainer` |
| Online / semi-supervised / self-supervised | `specializations/training/OnlineLearnerTrainer`, `SemiSupervisedTrainer`, `SelfSupervisedPretrainer` |
| Threshold optimisation | `specializations/evaluation/ThresholdOptimizer` |
| Calibration | `specializations/evaluation/CalibrationFitter` |
| ROC-AUC curve analysis | `specializations/evaluation/ROCAUCAnalyzer` |
| Confusion matrix analysis | `specializations/evaluation/ConfusionMatrixAnalyzer` |
| Residual analysis | `specializations/evaluation/ResidualAnalyzer` |
| Prediction intervals | `specializations/evaluation/PredictionIntervalEstimator` |
| Backtesting | `specializations/evaluation/BacktestingEvaluator` |
| NLG evaluation (BLEU / ROUGE) | `specializations/evaluation/NLGEvaluator` |
| Fairness audit | `specializations/evaluation/FairnessAuditor` |
| Adversarial robustness | `specializations/evaluation/AdversarialRobustnessEvaluator` |
| Canary deployment | `specializations/production/CanaryDeployer` |
| A/B test deployment | `specializations/production/ABTestPipeline` |
| Data drift detection | `specializations/production/DataDriftDetector` |
| Concept drift detection | `specializations/production/ConceptDriftDetector` |
| Prediction drift monitoring | `specializations/production/PredictionDriftMonitor` |
| Performance-triggered retraining | `specializations/production/PerformanceTriggeredRetrainer` |
| Batch inference pipeline | `specializations/production/BatchInferencePipeline` |
| SHAP explanations | `specializations/production/SHAPExplainer` |
| LIME explanations | `specializations/production/LIMEExplainer` |
| Time-series forecasting pipeline | `specializations/task_pipelines/TimeSeriesForecastingPipeline` |
| Anomaly detection pipeline | `specializations/task_pipelines/AnomalyDetectionPipeline` |
| Collaborative filtering pipeline | `specializations/task_pipelines/CollaborativeFilteringPipeline` |
| Text classification pipeline | `specializations/task_pipelines/TextClassificationPipeline` |
| Named entity recognition pipeline | `specializations/task_pipelines/NamedEntityRecognitionPipeline` |
| Image classification pipeline | `specializations/task_pipelines/ImageClassificationPipeline` |
| Clustering pipeline | `specializations/task_pipelines/ClusteringPipeline` |
| Dimensionality reduction pipeline | `specializations/task_pipelines/DimensionalityReductionPipeline` |
| Active learning loop | `specializations/task_pipelines/ActiveLearningLoop` |

---

*See also: [pirn AGENTIC_USE.md](../../AGENTIC_USE.md)*
