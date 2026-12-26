"""Seismic survey analysis pipeline — static DAG over SEG-Y trace data.

Loads a set of synthetic SEG-Y traces, normalises amplitude and geometry,
then runs four independent analysers in parallel before assembling a survey
report.

Pipeline shape:

    TraceLoader ──► TraceNormaliser ──┬──► FrequencyAnalyser   ──┐
                                      ├──► AmplitudeScorer     ──┤
                                      ├──► VelocityEstimator   ──┼──► SurveyReport
                                      └──► HorizonPicker       ──┘

Working with real SEG-Y data:

    Replace ``SyntheticSurveys.traces()`` with bytes decoded by ``SegyFormat``:

        from pirn.connectors.file_formats.segy_format import SegyFormat

        fmt = SegyFormat(sample_rate=2000)
        traces = await fmt.decode(segy_bytes)   # one record per trace

    Each trace record has: trace_index (int), header (dict), data (float32 bytes).
    ``TraceLoader`` accepts that list directly.

Run with:
    uv run python -m examples.domain_formats.seismic_survey_pipeline
"""

from __future__ import annotations

from pathlib import Path

from pirn.backends.sqlite.sqlite_history import SQLiteHistory
from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from examples.domain_formats.seismic_survey_pipeline.amplitude_scorer import AmplitudeScorer
from examples.domain_formats.seismic_survey_pipeline.frequency_analyser import FrequencyAnalyser
from examples.domain_formats.seismic_survey_pipeline.horizon_picker import HorizonPicker
from examples.domain_formats.seismic_survey_pipeline.survey_report import SurveyReport
from examples.domain_formats.seismic_survey_pipeline.survey_result import SurveyResult
from examples.domain_formats.seismic_survey_pipeline.synthetic_surveys import SyntheticSurveys
from examples.domain_formats.seismic_survey_pipeline.trace_loader import TraceLoader
from examples.domain_formats.seismic_survey_pipeline.trace_normaliser import TraceNormaliser
from examples.domain_formats.seismic_survey_pipeline.velocity_estimator import VelocityEstimator


class SeismicSurveyPipelineExample:
    """Builds the seismic survey tapestry and runs it over each synthetic survey."""

    @staticmethod
    def build_tapestry(history=None) -> Tapestry:
        with Tapestry(history=history) as t:
            survey_name = Parameter("survey_name", str, _config=KnotConfig(id="survey_name"))
            raw_traces = Parameter("traces", list, _config=KnotConfig(id="raw_traces"))

            loaded = TraceLoader(
                traces=raw_traces,
                survey_name=survey_name,
                _config=KnotConfig(id="loaded"),
            )
            normalised = TraceNormaliser(
                traces=loaded,
                _config=KnotConfig(id="normalised"),
            )
            freq = FrequencyAnalyser(
                survey=normalised,
                _config=KnotConfig(id="frequency"),
            )
            amp = AmplitudeScorer(
                survey=normalised,
                _config=KnotConfig(id="amplitude"),
            )
            vel = VelocityEstimator(
                survey=normalised,
                _config=KnotConfig(id="velocity"),
            )
            horizons = HorizonPicker(
                survey=normalised,
                _config=KnotConfig(id="horizons"),
            )
            SurveyReport(
                survey_name=survey_name,
                survey=normalised,
                frequency=freq,
                amplitude=amp,
                velocity=vel,
                horizons=horizons,
                _config=KnotConfig(id="report"),
            )
        return t

    @staticmethod
    async def main() -> None:
        """Run every synthetic survey through the tapestry and print its summary."""
        history = SQLiteHistory(path=str(Path(__file__).resolve().parents[2] / "pirn.db"))
        t = SeismicSurveyPipelineExample.build_tapestry(history=history)

        print("\n── Seismic Survey Analysis Pipeline ──\n")

        for survey_name in SyntheticSurveys.survey_names():
            traces = SyntheticSurveys.traces(survey_name)
            req = RunRequest(
                parameters={
                    "survey_name": survey_name,
                    "traces": traces,
                }
            )
            r = await t.run(req)
            if not r.succeeded:
                exc = r.exceptions[0]
                print(f"  FAILED ({exc.knot_id}): {exc.message[:80]}")
                continue
            result: SurveyResult = r.outputs["report"]
            print(result.summary())
            print()
