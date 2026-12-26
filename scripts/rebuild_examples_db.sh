#!/usr/bin/env bash
# Drops examples/pirn.db (if it exists) then re-runs every example module
# so the DB is rebuilt from scratch with fresh run history.
#
# Usage:
#   ./scripts/rebuild_examples_db.sh          # from repo root
#   bash scripts/rebuild_examples_db.sh

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DB_PATH="$REPO_ROOT/examples/pirn.db"
cd "$REPO_ROOT"

# ---------------------------------------------------------------------------
# Drop
# ---------------------------------------------------------------------------
if [ -f "$DB_PATH" ]; then
    echo "Dropping $DB_PATH"
    rm "$DB_PATH"
else
    echo "No existing DB found — starting fresh"
fi

# ---------------------------------------------------------------------------
# Example modules, run as `python -m <module>` (order: core → financial → domain_formats → llm_agent)
# ---------------------------------------------------------------------------
EXAMPLES=(
    "examples.data_pipeline.simple_etl"
    "examples.data_pipeline.complex_analytics"
    "examples.lab_batch.lab_batch"
    "examples.content_moderation"
    "examples.document_analysis.document_analysis"
    "examples.pipeline_composition.sub_tapestry"
    "examples.software_execution.request_handler"
    "examples.software_execution.ci_pipeline"
    "examples.financial.fraud_detection"
    "examples.financial.loan_underwriting"
    "examples.domain_formats.weather_forecast_pipeline"
    "examples.domain_formats.geospatial_layer_analysis"
    "examples.domain_formats.ml_evaluation_loop"
    "examples.domain_formats.medical_triage_agent"
    "examples.domain_formats.seismic_survey_pipeline"
    "examples.domain_formats.genomics_batch_qc"
    "examples.domain_formats.hl7v2_message_router"
    "examples.llm_agent.agent_loop"
    "examples.llm_agent.agent_loop_v2"
    "examples.llm_agent.chatbot_pipeline"
)

# ---------------------------------------------------------------------------
# Run each example, collect pass/fail
# ---------------------------------------------------------------------------
PASS=()
FAIL=()

total=${#EXAMPLES[@]}
idx=0

for module in "${EXAMPLES[@]}"; do
    idx=$((idx + 1))
    name="${module#examples.}"
    printf "[%2d/%d] %-55s " "$idx" "$total" "$name"

    if output=$(python -m "$module" 2>&1); then
        echo "OK"
        PASS+=("$name")
    else
        echo "FAIL"
        echo "--- output ---"
        echo "$output" | tail -20
        echo "--------------"
        FAIL+=("$name")
    fi
done

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
echo ""
echo "========================================="
echo "  Results: ${#PASS[@]} passed, ${#FAIL[@]} failed"
echo "========================================="
if [ ${#FAIL[@]} -gt 0 ]; then
    echo ""
    echo "Failed:"
    for f in "${FAIL[@]}"; do
        echo "  ✗ $f"
    done
    exit 1
fi
