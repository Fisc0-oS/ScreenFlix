#!/usr/bin/env bash
# Run the ScreenFlix server locally without Docker (ffmpeg must be on PATH).
set -euo pipefail
cd "$(dirname "$0")/.."

export STORAGE_ROOT="${STORAGE_ROOT:-$(pwd)/data}"
export API_KEY="${API_KEY:-dev-local-key}"
export MEDIAMTX_API_URL="${MEDIAMTX_API_URL:-http://localhost:9997}"
export PUBLIC_HLS_PORT="${PUBLIC_HLS_PORT:-8888}"
export PUBLIC_HOST="${PUBLIC_HOST:-localhost}"
export RTMP_PUBLISH_USER="${RTMP_PUBLISH_USER:-screenflix}"
export RTMP_PUBLISH_PASS="${RTMP_PUBLISH_PASS:-dev-local-pass}"
export HLS_RETENTION_DAYS="${HLS_RETENTION_DAYS:-30}"
export ADMIN_USERNAME="${ADMIN_USERNAME:-admin}"
export ADMIN_PASSWORD="${ADMIN_PASSWORD:-dev-local-admin-pw}"

mkdir -p "$STORAGE_ROOT"

if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate
pip install -q -r server/requirements.txt

exec uvicorn server.app:app --reload --host 0.0.0.0 --port 8000
