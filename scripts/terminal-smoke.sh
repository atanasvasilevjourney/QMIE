#!/usr/bin/env bash
# Terminal + core API smoke (no browser). Usage:
#   ./scripts/terminal-smoke.sh
#   BASE_URL=https://qmie.onrender.com ./scripts/terminal-smoke.sh
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8080}"

check_json() {
  local path="$1"
  local expr="$2"
  curl -sfS "${BASE_URL}${path}" | python3 -c "
import json, sys
d = json.load(sys.stdin)
assert ${expr}, d
print('ok', '${path}')
"
}

echo "Smoke: ${BASE_URL}"

check_json "/health" "d.get('status') in ('ok','degraded')"
check_json "/rules/catalog" "isinstance(d, dict) and len(d.get('rules', [])) > 0"
check_json "/rules/profile" "isinstance(d, dict) and 'rules_enabled' in d"
check_json "/rules/feed?limit=5" "isinstance(d, dict) and 'rows' in d"
check_json "/rules/stats" "isinstance(d, dict) and d.get('places_orders') is False"
check_json "/flow/screener?limit=3" "isinstance(d, dict) and 'rows' in d"

echo "All terminal smoke checks passed."