#!/usr/bin/env bash
# Start the Streamlit UI, bound to localhost:8501.
#   scripts/run_ui.sh            -> offline test data (no Google calls)
#   scripts/run_ui.sh google     -> real Google Maps API (uses .env key, costs money)
# Open http://localhost:8501 (from another machine: ssh -N -L 8501:localhost:8501 <server>)
set -euo pipefail
cd "$(dirname "$0")/.."
MODE="${1:-fixture}"
if [ "$MODE" = "fixture" ]; then
  export SOLAR_PROVIDER=fixture
  export DATABASE_URL="sqlite:////tmp/solar_ui_fixture.db"
else
  export SOLAR_PROVIDER=google
  # Live results (and the paid-call caches) go outside the repo so git stays clean.
  mkdir -p "$HOME/solar-scaling-data"
  export DATABASE_URL="sqlite:///$HOME/solar-scaling-data/solar_live.db"
fi
exec ./venv/bin/streamlit run streamlit_app.py
