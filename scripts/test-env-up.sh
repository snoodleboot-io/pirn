#!/usr/bin/env bash
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"

echo "==> Starting test services..."
# --remove-orphans: a container from a service this file no longer defines
# (the old `minio`, `redpanda`) would otherwise keep its host port, and the
# service that replaced it fails with "port is already allocated".
docker compose -f "$REPO/docker-compose.test.yml" up -d --remove-orphans

echo "==> Waiting for services to be healthy..."
for service in postgres valkey s3; do
    echo -n "    $service: "
    for i in $(seq 1 30); do
        status=$(docker compose -f "$REPO/docker-compose.test.yml" ps --format json "$service" 2>/dev/null \
            | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('Health','') or d.get('State',''))" 2>/dev/null || echo "starting")
        if [[ "$status" == "healthy" || "$status" == "running" ]]; then
            echo "ready"
            break
        fi
        if [[ $i -eq 30 ]]; then
            echo "timed out"
        fi
        sleep 1
    done
done

echo "==> Creating S3 bucket..."
# boto3 rather than MinIO's `mc` image, which is no longer published (PIR-882).
uv run --quiet --no-project --with boto3 python - <<'PY'
import boto3

client = boto3.client(
    "s3",
    endpoint_url="http://localhost:9000",
    aws_access_key_id="pirn",
    aws_secret_access_key="pirntestpassword",
    region_name="us-east-1",
)
try:
    client.create_bucket(Bucket="pirn-test")
except client.exceptions.BucketAlreadyOwnedByYou:
    pass
PY

echo "==> Exporting env vars..."
export PIRN_TEST_POSTGRES_URL="postgresql://pirn:pirn@localhost:5434/pirn_test"
export PIRN_TEST_VALKEY_URL="redis://localhost:6380/0"
export PIRN_TEST_KAFKA_URL="localhost:9092"
export PIRN_TEST_S3_ENDPOINT="http://localhost:9000"
export PIRN_TEST_S3_ACCESS_KEY="pirn"
export PIRN_TEST_S3_SECRET_KEY="pirntestpassword"
export PIRN_TEST_S3_BUCKET="pirn-test"

echo ""
echo "==> Services up. Run tests with:"
echo ""
echo "    source scripts/test-env-up.sh && uv run pytest -q"
echo ""
echo "    or for real-backend tests only:"
echo ""
echo "    source scripts/test-env-up.sh && uv run pytest -q -m 'needs_postgres or needs_valkey or needs_s3 or needs_kafka'"
