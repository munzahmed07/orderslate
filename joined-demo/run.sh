#!/usr/bin/env bash
# Joined demo: shop messages -> OrderSlate -> confirmed-order CSV -> PortalPilot -> mock portal -> verified.
# Runs offline (no API key). Usage: ./run.sh   (from this folder; expects PortalPilot cloned next to OrderSlate, or PORTALPILOT_DIR)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PY="${PYTHON:-python}"
PORTALPILOT="${PORTALPILOT_DIR:-$HERE/../../portalpilot}"
WORK="$(mktemp -d)"
echo "== 1. OrderSlate: messages to confirmed orders =="
(cd "$HERE/.." && "$PY" -m scripts.joined_demo_orders --out "$WORK/orders.csv")
echo; cat "$WORK/orders.csv"; echo
echo "== 2. PortalPilot: file into the portal, read back each record =="
(cd "$PORTALPILOT" && "$PY" -m pilot.file_csv "$WORK/orders.csv" --yes --local-portal --portal-db "$WORK/portal.db")
echo
echo "== 3. Run the same CSV again: nothing is filed twice =="
(cd "$PORTALPILOT" && "$PY" -m pilot.file_csv "$WORK/orders.csv" --yes --local-portal --portal-db "$WORK/portal.db")
