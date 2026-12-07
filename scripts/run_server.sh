#!/usr/bin/env bash
# Squishy Studio server entry point for WSL2 (docs/PROTOCOL.md section 5).
# Activates the WSL Python environment and execs the server in the foreground
# so SIGTERM/SIGINT reach Python directly for clean exit code 0 and PID cleanup.
#
# Usage (from project root):
#   bash scripts/run_server.sh [--port N] [--pace wall|free|step]
#       [--test-commands] [--allow-no-origin] [--seed N] [--client-dir PATH]
#       [--position-encoding f32|u16] [--backend toy]

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

# shellcheck source=scripts/env.sh
source "${SCRIPT_DIR}/env.sh"

cd "${PROJECT_ROOT}"
exec python -m server "$@"
