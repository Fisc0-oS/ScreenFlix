#!/usr/bin/env bash
# Compiles web/css/app.css from tailwind.config.js + web/css/input.css using
# the Tailwind standalone CLI (no Node/npm required). Download the CLI once:
#   curl -sL -o /usr/local/bin/tailwindcss \
#     https://github.com/tailwindlabs/tailwindcss/releases/download/v3.4.19/tailwindcss-linux-x64
#   chmod +x /usr/local/bin/tailwindcss
set -euo pipefail
cd "$(dirname "$0")/.."

TAILWIND_BIN="${TAILWIND_BIN:-tailwindcss}"

"$TAILWIND_BIN" -i web/css/input.css -o web/css/app.css --minify
