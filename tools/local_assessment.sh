#!/usr/bin/env bash
# Assess a SentinelOps checkout on this machine. AWS and Claude are simulated, so nothing here can pass a launch.
# Usage: tools/local_assessment.sh <repo dir> <output dir>
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"; repo="$(cd "$1" && pwd)"; mkdir -p "$2"; out="$(cd "$2" && pwd)"
export AWS_ACCESS_KEY_ID=testing AWS_SECRET_ACCESS_KEY=testing AWS_REGION=us-east-1 AWS_DEFAULT_REGION=us-east-1 NO_PROXY=127.0.0.1 no_proxy=127.0.0.1
unset AWS_SESSION_TOKEN
trap 'kill $(jobs -p) 2>/dev/null || true' EXIT
(cd "$repo/backend" && npm ci --ignore-scripts --silent && npx tsc)
moto_server -H 127.0.0.1 -p 5055 >/dev/null 2>&1 &
python3 "$here/tests/support/mock_claude.py" 8902 >/dev/null 2>&1 &
sleep 4
curl -fsS -X POST http://127.0.0.1:8902/_set -d '{"reply":{"probableCause":"Simulated cause","confidence":80,"impactedComponent":"simulated","reasoning":"Simulated.","actions":["Simulated action"]},"stop":"end_turn"}' >/dev/null
export AWS_ENDPOINT_URL=http://127.0.0.1:5055 ANTHROPIC_BASE_URL=http://127.0.0.1:8902 DYNAMODB_TABLE_NAME=local SSM_API_KEY_PATH=local-key
python3 - <<'P'
import boto3
boto3.client("dynamodb").create_table(TableName="local", BillingMode="PAY_PER_REQUEST", KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}], AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}])
boto3.client("ssm").put_parameter(Name="local-key", Value="simulated", Type="SecureString")
P
COMMIT_SHA="$(git -C "$repo" rev-parse HEAD)" node "$here/targets/sentinelops/local_server.js" "$repo" 8903 2>"$out/server.log" >"$out/server.log" &
sleep 2
TOKEN_RESPONDER=local:responder TOKEN_NO_ROLE=local: python3 "$here/targets/sentinelops/assess.py" --repo "$repo" --commit "$(git -C "$repo" rev-parse HEAD)" \
  --url http://127.0.0.1:8903 --environment local-simulation --claude simulated --out "$out"
rm -f "$out/server.log"
