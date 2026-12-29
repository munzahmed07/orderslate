#!/usr/bin/env bash
# Joined demo: shop messages -> OrderSlate -> confirmed-order CSV -> PortalPilot -> mock portal -> verified.
# Runs offline (no API key). Usage: ./run.sh
# Expects this folder inside the orderslate repo, and a portalpilot checkout at ../../portalpilot
# (or set PORTALPILOT_DIR).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PY="${PYTHON:-python}"
WORK="$(mktemp -d)"
PP_DIR="${PORTALPILOT_DIR:-$HERE/../../portalpilot}"
echo "== 1. OrderSlate: messages to confirmed orders =="
(cd "$HERE/.." && "$PY" -m scripts.joined_demo_orders --out "$WORK/orders.csv")
echo; cat "$WORK/orders.csv"; echo
echo "== 2. PortalPilot: file into the portal, read back each record =="
(cd "$PP_DIR" && "$PY" -m pilot.file_csv "$WORK/orders.csv" --yes --local-portal --portal-db "$WORK/portal.db")
echo
echo "== 3. Run the same CSV again: nothing is filed twice =="
(cd "$PP_DIR" && "$PY" -m pilot.file_csv "$WORK/orders.csv" --yes --local-portal --portal-db "$WORK/portal.db")
